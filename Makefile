#TARGET = targetpingpong
TARGET = targetnbody

.PHONY: default
default: build

.PHONY: setup
setup:
	if [ ! -d pypy ]; then git clone https://github.com/pypy/pypy.git --depth=1; fi


.PHONY: build
build: _pypy_binary/bin/python setup $(TARGET).py
	PYTHONPATH=. ./_pypy_binary/bin/python2 ./pypy/rpython/bin/rpython -Ojit $(TARGET).py
	mv $(TARGET)-c $(TARGET)-jit

.PHONY: build-O2
build-O2: _pypy_binary/bin/python setup $(TARGET).py
	PYTHONPATH=. ./_pypy_binary/bin/python2 ./pypy/rpython/bin/rpython -O2 $(TARGET).py
	mv $(TARGET)-c $(TARGET)-O2-c


_pypy_binary/bin/python:  ## Download a PyPy binary
	mkdir -p _pypy_binary
	python3 get_pypy_to_download.py
	tar -C _pypy_binary --strip-components=1 -xf pypy.tar.bz2
	rm pypy.tar.bz2
	./_pypy_binary/bin/python -m ensurepip
	./_pypy_binary/bin/python -mpip install "hypothesis<4.40" junit_xml coverage==5.5 "pdbpp==0.10.3"
