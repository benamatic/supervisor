"""Build an offline Windows Sandbox language pack from pinned, local assets."""
from pathlib import Path
import hashlib
import sys
import zipfile

PINS = {
    "pocketsphinx-5.1.1-cp313-cp313-win_amd64.whl":"2ba7e6789a67119f581b85d156e523cd1876af5d30ebacbf7ed3cd85f61ec382",
    "tesserocr-2.13.0-cp313-cp313-win_amd64.whl":"980236d904b58f10b4251a015d0262968e1cb51aeb00e47c608e666c32ab4027",
    "eng.traineddata":"7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}


def pack(folder, destination):
    from io import BytesIO
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, digest in PINS.items():
            data = (folder/name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Changed asset " + name)
            if name.endswith(".whl"):
                with zipfile.ZipFile(BytesIO(data)) as wheel:
                    for entry in wheel.namelist():
                        if not entry.endswith(("/",".lm.bin")):
                            bundle.writestr("dependencies/"+entry, wheel.read(entry))
            else:
                bundle.writestr("dependencies/"+name, data)
    print(hashlib.sha256(destination.read_bytes()).hexdigest())


if __name__ == "__main__":
    pack(Path(sys.argv[1]), Path(sys.argv[2]))
