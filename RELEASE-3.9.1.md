# TuxSync 3.9.1

Packaging release. The program itself behaves exactly as 3.9.0.

* Version number bumped so apt treats this as an upgrade from 3.9.0 (the previous rebuild kept the 3.9.0 number).
* The Qt GUI library `python3-pyside6.qtwidgets` is Recommended, so apt installs it where the distribution has it. On releases without it (Linux Mint 22 / Ubuntu 24.04) install it with pip: `pip install --user --break-system-packages PySide6-Essentials`.
* Menu and launcher icons at 16, 22, 24, 32 and 512 px, alongside 48 to 256 px.
* Package maintainer address set in the package metadata.
* User guide rebuilt for 3.9.1.
