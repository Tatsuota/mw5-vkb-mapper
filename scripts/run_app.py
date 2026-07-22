"""PyInstaller entry point for the standalone MW5 VKB HOSAS Mapper.

(Equivalent to ``python -m mw5_vkb_mapper``, but a plain script so PyInstaller
can freeze it into a single windowed .exe.)
"""

from mw5_vkb_mapper.app import main

if __name__ == "__main__":
    main()
