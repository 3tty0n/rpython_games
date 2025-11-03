from rpython.rtyper.lltypesystem import rffi, lltype
from rpython.rlib import jit
from rpython.translator.tool.cbuild import ExternalCompilationInfo

# SDL opaque pointers
SDL_Window_p   = rffi.VOIDP
SDL_Renderer_p = rffi.VOIDP

# Basic C aliases
Uint32 = rffi.UINT
Uint8  = rffi.UCHAR

# SDL constants (subset)
SDL_INIT_VIDEO = rffi.cast(Uint32, 0x00000020)
SDL_WINDOW_SHOWN = rffi.cast(Uint32, 0x00000004)
SDL_RENDERER_ACCELERATED = rffi.cast(Uint32, 0x00000002)

# Scancodes (SDL2)
SDL_SCANCODE_W      = 26
SDL_SCANCODE_S      = 22
SDL_SCANCODE_UP     = 82
SDL_SCANCODE_DOWN   = 81
SDL_SCANCODE_ESCAPE = 41

# ECI for all SDL calls
sdl_eci = ExternalCompilationInfo(
    includes=["SDL2/SDL.h"],
    libraries=["SDL2"],
)

# SDL function decls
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

# Rect struct and draw API
SDL_Rect = rffi.CStruct('SDL_Rect', ('x', rffi.INT), ('y', rffi.INT), ('w', rffi.INT), ('h', rffi.INT))  # Note: use .c_x, .c_y, .c_w, .c_h
# SDL_RenderFillRect takes a const SDL_Rect*; use lltype.Ptr(SDL_Rect)
SDL_RenderFillRect = rffi.llexternal(
    "SDL_RenderFillRect",
    [SDL_Renderer_p, lltype.Ptr(SDL_Rect)],
    rffi.INT,
    compilation_info=sdl_eci
)

SDL_GetTicks = rffi.llexternal("SDL_GetTicks", [], Uint32, compilation_info=sdl_eci)

# Helpers ---------------------------------------------------------------------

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

# Game constants ---------------------------------------------------------------
WIDTH  = 480
HEIGHT = 270
FPS    = 60
FRAME_MS = rffi.cast(Uint32, 1000 // FPS)

PADDLE_W = 6
PADDLE_H = 42
PADDLE_SPEED = 4

BALL_SIZE = 6
BALL_SPEED_X = 3
BALL_SPEED_Y = 2

# Utility functions ------------------------------------------------------------

def clamp(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def rect_intersect(ax, ay, aw, ah, bx, by, bw, bh):
    # axis-aligned rectangles intersection
    if ax + aw <= bx:
        return False
    if bx + bw <= ax:
        return False
    if ay + ah <= by:
        return False
    if by + bh <= ay:
        return False
    return True

# Main ------------------------------------------------------------------------

def entry_point(argv):
    if not check_ok(SDL_Init(SDL_INIT_VIDEO), "SDL_Init"):
        return 1

    title = rffi.str2charp("RPython SDL2 Pong")
    try:
        win = SDL_CreateWindow(title, 100, 100, WIDTH, HEIGHT, SDL_WINDOW_SHOWN)
    finally:
        rffi.free_charp(title)

    if not check_nonnull(win, "window"):
        SDL_Quit()
        return 1

    ren = SDL_CreateRenderer(win, -1, SDL_RENDERER_ACCELERATED)
    if not check_nonnull(ren, "renderer"):
        SDL_DestroyWindow(win)
        SDL_Quit()
        return 1

    # paddles, ball state
    lp_x = 16
    lp_y = HEIGHT // 2 - PADDLE_H // 2
    rp_x = WIDTH - 16 - PADDLE_W
    rp_y = HEIGHT // 2 - PADDLE_H // 2

    bx = WIDTH // 2 - BALL_SIZE // 2
    by = HEIGHT // 2 - BALL_SIZE // 2
    bvx = BALL_SPEED_X
    bvy = BALL_SPEED_Y

    running = True
    # keyboard
    numkeys_p = lltype.malloc(rffi.CArray(rffi.INT), 1, zero=True, flavor='raw')

    # rect holder (single SDL_Rect*)
    rect_p = lltype.malloc(SDL_Rect, flavor='raw')

    start = SDL_GetTicks()
    frame = 0
    while running:
        # Input
        SDL_PumpEvents()
        kstate = SDL_GetKeyboardState(numkeys_p)
        if kstate:
            if rffi.cast(lltype.Signed, kstate[SDL_SCANCODE_ESCAPE]) != 0:
                running = False
            # left paddle
            if rffi.cast(lltype.Signed, kstate[SDL_SCANCODE_W]) != 0:
                lp_y -= PADDLE_SPEED
            if rffi.cast(lltype.Signed, kstate[SDL_SCANCODE_S]) != 0:
                lp_y += PADDLE_SPEED
            # right paddle
            if rffi.cast(lltype.Signed, kstate[SDL_SCANCODE_UP]) != 0:
                rp_y -= PADDLE_SPEED
            if rffi.cast(lltype.Signed, kstate[SDL_SCANCODE_DOWN]) != 0:
                rp_y += PADDLE_SPEED

        # clamp paddles
        lp_y = clamp(lp_y, 0, HEIGHT - PADDLE_H)
        rp_y = clamp(rp_y, 0, HEIGHT - PADDLE_H)

        # Update ball
        bx += bvx
        by += bvy

        # wall bounce
        if by <= 0:
            by = 0
            bvy = -bvy
        elif by + BALL_SIZE >= HEIGHT:
            by = HEIGHT - BALL_SIZE
            bvy = -bvy

        # paddle collision
        if rect_intersect(bx, by, BALL_SIZE, BALL_SIZE, lp_x, lp_y, PADDLE_W, PADDLE_H):
            bx = lp_x + PADDLE_W
            bvx = -bvx
        elif rect_intersect(bx, by, BALL_SIZE, BALL_SIZE, rp_x, rp_y, PADDLE_W, PADDLE_H):
            bx = rp_x - BALL_SIZE
            bvx = -bvx

        # reset if out of bounds
        if bx < -32 or bx > WIDTH + 32:
            bx = WIDTH // 2 - BALL_SIZE // 2
            by = HEIGHT // 2 - BALL_SIZE // 2
            bvx = -bvx  # serve to the scorer
            bvy = BALL_SPEED_Y if (frame & 1) == 0 else -BALL_SPEED_Y

        # Render
        SDL_SetRenderDrawColor(ren, rffi.cast(Uint8, 0), rffi.cast(Uint8, 0), rffi.cast(Uint8, 0), rffi.cast(Uint8, 255))
        SDL_RenderClear(ren)

        # paddles: white
        SDL_SetRenderDrawColor(ren, rffi.cast(Uint8, 255), rffi.cast(Uint8, 255), rffi.cast(Uint8, 255), rffi.cast(Uint8, 255))

        # left paddle
        rect_p.c_x = rffi.cast(rffi.INT, lp_x)
        rect_p.c_y = rffi.cast(rffi.INT, lp_y)
        rect_p.c_w = rffi.cast(rffi.INT, PADDLE_W)
        rect_p.c_h = rffi.cast(rffi.INT, PADDLE_H)
        # draw left paddle
        SDL_RenderFillRect(ren, rect_p)

        # right paddle
        rect_p.c_x = rffi.cast(rffi.INT, rp_x)
        rect_p.c_y = rffi.cast(rffi.INT, rp_y)
        rect_p.c_w = rffi.cast(rffi.INT, PADDLE_W)
        rect_p.c_h = rffi.cast(rffi.INT, PADDLE_H)
        # draw right paddle
        SDL_RenderFillRect(ren, rect_p)

        # ball
        rect_p.c_x = rffi.cast(rffi.INT, bx)
        rect_p.c_y = rffi.cast(rffi.INT, by)
        rect_p.c_w = rffi.cast(rffi.INT, BALL_SIZE)
        rect_p.c_h = rffi.cast(rffi.INT, BALL_SIZE)
        # draw ball
        SDL_RenderFillRect(ren, rect_p)

        SDL_RenderPresent(ren)

        frame += 1
        now = SDL_GetTicks()
        elapsed = now - start
        if elapsed >= rffi.cast(Uint32, 1000):
            fps = frame
            frames = 0
            start = now
            fps_int = rffi.cast(lltype.Signed, fps)
            print "FPS: ", elapsed
        SDL_Delay(FRAME_MS)

    # cleanup
    lltype.free(numkeys_p, flavor='raw')
    lltype.free(rect_p, flavor='raw')

    SDL_DestroyRenderer(ren)
    SDL_DestroyWindow(win)
    SDL_Quit()
    return 0


def target(driver, args):
    return entry_point, None

