# RPython + SDL2: N-Body toy (O(N^2), softening, Euler)
# ------------------------------------------------------
# ESC to quit. Deterministic initial layout (no random module).
# Build: pypy3 rpython/bin/rpython -O2 rpython_sdl2_nbody.py
# Run:   ./rpython_sdl2_nbody

from rpython.rtyper.lltypesystem import rffi, lltype
from rpython.translator.tool.cbuild import ExternalCompilationInfo
from rpython.rlib import jit  # JIT hooks
import math

# --- SDL2 binding boilerplate -------------------------------------------------
SDL_Window_p   = rffi.VOIDP
SDL_Renderer_p = rffi.VOIDP
Uint32 = rffi.UINT
Uint8  = rffi.UCHAR

SDL_INIT_VIDEO = rffi.cast(Uint32, 0x00000020)
SDL_WINDOW_SHOWN = rffi.cast(Uint32, 0x00000004)
SDL_RENDERER_ACCELERATED = rffi.cast(Uint32, 0x00000002)

sdl_eci = ExternalCompilationInfo(
    includes=["SDL2/SDL.h"],
    libraries=["SDL2"],
)

SDL_Init = rffi.llexternal("SDL_Init", [Uint32], rffi.INT, compilation_info=sdl_eci)
SDL_Quit = rffi.llexternal("SDL_Quit", [], lltype.Void, compilation_info=sdl_eci)
SDL_CreateWindow = rffi.llexternal(
    "SDL_CreateWindow",
    [rffi.CCHARP, rffi.INT, rffi.INT, rffi.INT, rffi.INT, Uint32],
    SDL_Window_p, compilation_info=sdl_eci)
SDL_DestroyWindow = rffi.llexternal("SDL_DestroyWindow", [SDL_Window_p], lltype.Void, compilation_info=sdl_eci)
SDL_CreateRenderer = rffi.llexternal("SDL_CreateRenderer", [SDL_Window_p, rffi.INT, Uint32], SDL_Renderer_p, compilation_info=sdl_eci)
SDL_DestroyRenderer = rffi.llexternal("SDL_DestroyRenderer", [SDL_Renderer_p], lltype.Void, compilation_info=sdl_eci)
SDL_SetRenderDrawColor = rffi.llexternal("SDL_SetRenderDrawColor", [SDL_Renderer_p, Uint8, Uint8, Uint8, Uint8], rffi.INT, compilation_info=sdl_eci)
SDL_RenderClear = rffi.llexternal("SDL_RenderClear", [SDL_Renderer_p], rffi.INT, compilation_info=sdl_eci)
SDL_RenderPresent = rffi.llexternal("SDL_RenderPresent", [SDL_Renderer_p], lltype.Void, compilation_info=sdl_eci)
SDL_Delay = rffi.llexternal("SDL_Delay", [Uint32], lltype.Void, compilation_info=sdl_eci)
SDL_GetError = rffi.llexternal("SDL_GetError", [], rffi.CCHARP, compilation_info=sdl_eci)
SDL_PumpEvents = rffi.llexternal("SDL_PumpEvents", [], lltype.Void, compilation_info=sdl_eci)
SDL_GetKeyboardState = rffi.llexternal("SDL_GetKeyboardState", [rffi.CArrayPtr(rffi.INT)], rffi.CArrayPtr(Uint8), compilation_info=sdl_eci)
SDL_GetTicks = rffi.llexternal("SDL_GetTicks", [], Uint32, compilation_info=sdl_eci)

SDL_Rect = rffi.CStruct('SDL_Rect', ('x', rffi.INT), ('y', rffi.INT), ('w', rffi.INT), ('h', rffi.INT))
SDL_RenderFillRect = rffi.llexternal(
    "SDL_RenderFillRect",
    [SDL_Renderer_p, lltype.Ptr(SDL_Rect)],
    rffi.INT,
    compilation_info=sdl_eci)

# --- Simulation parameters ----------------------------------------------------
WIDTH  = 800
HEIGHT = 600
FPS    = 60
FRAME_MS = rffi.cast(Uint32, 1000 // FPS)

N      = 128 * 5         # number of bodies (keep modest; O(N^2))
G      = 50.0             # gravitational constant (toy scale)
SOFT2  = 4.0              # softening^2 to avoid singularities
DT     = 0.016            # time step (~1/60s)
SCALE  = 120.0            # world units to pixels
# World bounds in world units (centered at 0,0)
X_MIN = -float(WIDTH)  / (2.0 * SCALE)
X_MAX =  float(WIDTH)  / (2.0 * SCALE)
Y_MIN = -float(HEIGHT) / (2.0 * SCALE)
Y_MAX =  float(HEIGHT) / (2.0 * SCALE)
BOUNCE = 0.98           # restitution for wall bounces
EPS     = 1e-3           # small nudge to stay inside after collision
VMIN    = 0.05           # deadzone: kill tiny post-bounce velocities to avoid chatter
TAN_DAMP= 0.995          # slight tangential damping on impact to reduce wall-sticking

# --- Helpers -----------------------------------------------------------------

def sdl_error(prefix):
    err_c = SDL_GetError()
    err = rffi.charp2str(err_c)
    print(prefix + ": " + err)


def check_nonnull(ptr, what):
    if not ptr:
        sdl_error("Failed to create " + what)
        return False
    return True


def check_ok(code, what):
    if code < 0:
        sdl_error(what + " failed")
        return False
    return True

# --- NBody core + JIT --------------------------------------------------------

# Hot loops: force tracing in the O(N^2) kernel
stepdriver = jit.JitDriver(
    greens=[],
    reds=['i','j','px','py','vx','vy','mass','fx','fy','xi','yi']
)


def init_bodies(px, py, vx, vy, mass):
    # Place bodies on several rings with tangential velocity
    cx = 0.0
    cy = 0.0
    rings = 4
    per = N // rings
    r0 = 0.5
    dr = 0.35
    i = 0
    ring = 0
    while ring < rings:
        rad = r0 + dr * ring
        j = 0
        while j < per and i < N:
            ang = (2.0 * math.pi) * (float(j) / float(per))
            x = cx + rad * math.cos(ang)
            y = cy + rad * math.sin(ang)
            # circular-ish velocity perpendicular to radius
            v = math.sqrt(G / (rad + 0.01)) * 0.5
            vx_i = -v * math.sin(ang)
            vy_i =  v * math.cos(ang)
            px[i] = x
            py[i] = y
            vx[i] = vx_i
            vy[i] = vy_i
            mass[i] = 1.0
            i += 1
            j += 1
        ring += 1
    while i < N:
        px[i] = cx
        py[i] = cy
        vx[i] = 0.0
        vy[i] = 0.0
        mass[i] = 1.0
        i += 1


def step(px, py, vx, vy, mass):  # JIT-hot
    i = 0
    while i < N:
        # JIT: begin outer i-loop
        #stepdriver.jit_merge_point(i=i, j=0, px=px, py=py, vx=vx, vy=vy, mass=mass, fx=0.0, fy=0.0, xi=0.0, yi=0.0)
        fx = 0.0
        fy = 0.0
        xi = px[i]
        yi = py[i]
        j = 0
        while j < N:
            # JIT hints for inner loop
            stepdriver.can_enter_jit(i=i, j=j, px=px, py=py, vx=vx, vy=vy, mass=mass, fx=fx, fy=fy, xi=xi, yi=yi)
            stepdriver.jit_merge_point(i=i, j=j, px=px, py=py, vx=vx, vy=vy, mass=mass, fx=fx, fy=fy, xi=xi, yi=yi)
            if j != i:
                dx = px[j] - xi
                dy = py[j] - yi
                r2 = dx*dx + dy*dy + SOFT2
                inv_r = 1.0 / math.sqrt(r2)
                inv_r3 = inv_r * inv_r * inv_r
                s = G * mass[j] * inv_r3
                fx += dx * s
                fy += dy * s
            j += 1
        vx[i] += fx * DT
        vy[i] += fy * DT
        px[i] += vx[i] * DT
        py[i] += vy[i] * DT
        # bounce on world bounds with nudge + deadzone to avoid sticking
        # X-axis
        if px[i] < X_MIN:
            px[i] = X_MIN + EPS
            if vx[i] < 0.0:
                vx[i] = -vx[i] * BOUNCE
            # tiny velocities cause jitter: kill them
            if vx[i] < VMIN:
                vx[i] = 0.0
            # slight tangential damping (y) on impact
            vy[i] = vy[i] * TAN_DAMP
        elif px[i] > X_MAX:
            px[i] = X_MAX - EPS
            if vx[i] > 0.0:
                vx[i] = -vx[i] * BOUNCE
            if vx[i] > -VMIN and vx[i] < VMIN:
                vx[i] = 0.0
            vy[i] = vy[i] * TAN_DAMP
        # Y-axis
        if py[i] < Y_MIN:
            py[i] = Y_MIN + EPS
            if vy[i] < 0.0:
                vy[i] = -vy[i] * BOUNCE
            if vy[i] < VMIN:
                vy[i] = 0.0
            vx[i] = vx[i] * TAN_DAMP
        elif py[i] > Y_MAX:
            py[i] = Y_MAX - EPS
            if vy[i] > 0.0:
                vy[i] = -vy[i] * BOUNCE
            if vy[i] > -VMIN and vy[i] < VMIN:
                vy[i] = 0.0
            vx[i] = vx[i] * TAN_DAMP
        i += 1

# --- Rendering ---------------------------------------------------------------

def world_to_screen(x, y):
    sx = int(x * SCALE) + WIDTH // 2
    sy = int(y * SCALE) + HEIGHT // 2
    return sx, sy

# --- Main --------------------------------------------------------------------

def entry_point(argv):
    if not check_ok(SDL_Init(SDL_INIT_VIDEO), "SDL_Init"):
        return 1

    title = rffi.str2charp("RPython SDL2 NBody")
    try:
        win = SDL_CreateWindow(title, 50, 50, WIDTH, HEIGHT, SDL_WINDOW_SHOWN)
    finally:
        rffi.free_charp(title)

    if not check_nonnull(win, "window"):
        SDL_Quit(); return 1

    ren = SDL_CreateRenderer(win, -1, SDL_RENDERER_ACCELERATED)
    if not check_nonnull(ren, "renderer"):
        SDL_DestroyWindow(win); SDL_Quit(); return 1

    # allocate arrays
    px = [0.0] * N
    py = [0.0] * N
    vx = [0.0] * N
    vy = [0.0] * N
    mass = [0.0] * N
    init_bodies(px, py, vx, vy, mass)

    running = True
    numkeys_p = lltype.malloc(rffi.CArray(rffi.INT), 1, zero=True, flavor='raw')
    rect_p = lltype.malloc(SDL_Rect, flavor='raw')

    # FPS counter
    frames = 0
    t0 = SDL_GetTicks()

    while running:
        # input
        SDL_PumpEvents()
        ks = SDL_GetKeyboardState(numkeys_p)
        if ks and (rffi.cast(lltype.Signed, ks[41]) != 0):  # ESC scancode=41
            running = False

        # simulate
        step(px, py, vx, vy, mass)

        # render
        SDL_SetRenderDrawColor(ren, rffi.cast(Uint8, 0), rffi.cast(Uint8, 0), rffi.cast(Uint8, 0), rffi.cast(Uint8, 255))
        SDL_RenderClear(ren)

        SDL_SetRenderDrawColor(ren, rffi.cast(Uint8, 255), rffi.cast(Uint8, 255), rffi.cast(Uint8, 255), rffi.cast(Uint8, 255))
        i = 0
        while i < N:
            sx, sy = world_to_screen(px[i], py[i])
            rect_p.c_x = rffi.cast(rffi.INT, sx)
            rect_p.c_y = rffi.cast(rffi.INT, sy)
            rect_p.c_w = rffi.cast(rffi.INT, 2)
            rect_p.c_h = rffi.cast(rffi.INT, 2)
            SDL_RenderFillRect(ren, rect_p)
            i += 1

        SDL_RenderPresent(ren)

        frames += 1
        #SDL_Delay(FRAME_MS)

        # print FPS once per second
        t1 = SDL_GetTicks()
        if t1 - t0 >= rffi.cast(Uint32, 1000):
            fps = frames
            frames = 0
            t0 = t1
            # Cast to Signed for safe printing
            print("FPS:", rffi.cast(lltype.Signed, fps))

    lltype.free(numkeys_p, flavor='raw')
    lltype.free(rect_p, flavor='raw')
    SDL_DestroyRenderer(ren)
    SDL_DestroyWindow(win)
    SDL_Quit()
    return 0


def target(driver, args):
    return entry_point, None


if __name__ == '__main__':
    import sys
    entry_point(sys.argv)
