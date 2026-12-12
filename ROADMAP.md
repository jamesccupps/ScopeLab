# Roadmap

Ideas for what comes next, roughly in order. Suggestions are welcome in the
[issues](https://github.com/jamesccupps/ScopeLab/issues).

- **Prebuilt images**: download the lab's images instead of building them, so a first install takes minutes, not
  half an hour.
- **VMs on Linux**: the sandbox and the LAN worker with KVM/libvirt, like Hyper-V on Windows.
- **macOS**: an installer for Apple Silicon (an arm64 Kali image; Ollama on the Mac itself).
- **A Windows sandbox** for Windows samples (needs a Windows image and license of your own).
- **Workers on other machines** over Tailscale: each with its own scope, reached only by the lab, so scans run from
  inside the network they target; a job queue so long scans run without a chat open.
- **Password cracking on the graphics card**: hashcat in its own container (offline, no scope needed), pausing local
  models while it runs; bigger wordlists.
- **A hardware bench**: physically connected devices as targets (USB, serial/UART, Bluetooth, SPI/I2C flash, logic
  analyzer captures), enforced by the bench's own tools.
- **More model picks** as new local models come out, checked against the registries for each release.
