packer {
  required_version = "= 1.13.1"
  required_plugins {
    qemu = {
      source  = "github.com/hashicorp/qemu"
      version = "= 1.1.8"
    }
  }
}

variable "iso" { type = string }
variable "iso_sha256" { type = string }
variable "password" {
  type      = string
  sensitive = true
}
variable "qemu_binary" { type = string }
variable "output" { type = string }
variable "assets" { type = string }
variable "image_index" {
  type    = number
  default = 1
}

source "qemu" "windows" {
  iso_url          = var.iso
  iso_checksum     = "sha256:${var.iso_sha256}"
  qemu_binary      = var.qemu_binary
  output_directory = var.output
  vm_name          = "windows.qcow2"
  accelerator      = "whpx"
  machine_type     = "q35"
  disk_size        = "64G"
  format           = "qcow2"
  disk_interface   = "ide"
  net_device       = "e1000"
  memory           = 6144
  cpus             = 4
  headless         = true
  communicator     = "winrm"
  winrm_username   = "Administrator"
  winrm_password   = var.password
  winrm_use_ssl    = true
  winrm_insecure   = true
  winrm_timeout    = "15m"
  disable_vnc      = true
  floppy_content = {
    "autounattend.xml" = templatefile("${path.root}/autounattend.xml.pkrtpl", {
      password = var.password
      image_index = var.image_index
    })
  }
  floppy_files = ["${path.root}/boot.ps1"]
  qemuargs = [
    # The pinned QEMU plugin skips boot typing with disable_vnc but still
    # supplies a VNC server argument. Override it for unattended builds.
    ["-vnc", "none"],
    ["-netdev", "user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:{{ .SSHHostPort }}-:5986"],
    ["-device", "e1000,netdev=net0"],
    ["-chardev", "null,id=qga"],
    ["-device", "virtio-serial-pci"],
    ["-device", "virtserialport,chardev=qga,name=org.qemu.guest_agent.0"]
  ]
  shutdown_command = "powershell -NoProfile -NonInteractive -Command \"Start-ScheduledTask -TaskName SupervisorSealBase\""
  shutdown_timeout = "10m"
}

build {
  sources = ["source.qemu.windows"]
  provisioner "powershell" {
    inline = ["New-Item -ItemType Directory -Force C:/Windows/Temp/sqa-assets | Out-Null"]
  }
  provisioner "file" {
    source      = var.assets
    destination = "C:/Windows/Temp/"
  }
  provisioner "powershell" {
    script = "${path.root}/provision.ps1"
  }
}
