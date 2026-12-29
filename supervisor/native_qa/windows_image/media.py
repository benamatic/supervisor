"""Write private WinPE answer media in a short-lived isolated interpreter."""
import hashlib
import io
from pathlib import Path
import secrets
import sys

HERE = Path(__file__).resolve().parent


def create(stage, wheel, digest, index, msi_sha):
    if not 1 <= index <= 256 or hashlib.sha256(wheel.read_bytes()).hexdigest() != digest:
        raise ValueError("Invalid Windows image index or ISO writer checksum")
    sys.path.insert(0, str(wheel))
    import pycdlib

    def add(name, data):
        if isinstance(data, str):
            data = data.replace("\n", "\r\n").encode("utf-8")
        path = "/" + name.upper().replace("-", "_") + ";1"
        disk.add_fp(io.BytesIO(data), len(data), iso_path=path, joliet_path="/" + name)

    def template(name):
        return (HERE / name).read_text(encoding="utf-8")

    disk = pycdlib.PyCdlib()
    disk.new(interchange_level=3, joliet=3, vol_ident="SQA_RESTORE")
    try:
        add("answer.xml", template("answer.txt").replace("${password}", secrets.token_hex(24) + "aA1!"))
        add("autounattend.xml", template("winpe.txt"))
        add("restore.cmd", template("restore.txt").replace("IMAGE_INDEX", str(index)))
        add("parts.txt", template("parts.txt"))
        add("finish.ps1", template("finish.ps1").replace("PINHASH", msi_sha))
        add("agent.ps1", (HERE.parent / "guest_agent_bootstrap.ps1").read_bytes())
        for name in ("vioser.inf", "vioser.cat", "vioser.sys"):
            add(name, (stage / "vioserial/2k25/amd64" / name).read_bytes())
        msi = (stage / "guest-agent/qemu-ga-x86_64.msi").read_bytes()
        if hashlib.sha256(msi).hexdigest() != msi_sha:
            raise ValueError("Guest agent checksum differs")
        add("qemu-ga.msi", msi)
        disk.write(str(stage / "answer.iso"))
    finally:
        disk.close()


if __name__ == "__main__":
    create(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]), sys.argv[5])
