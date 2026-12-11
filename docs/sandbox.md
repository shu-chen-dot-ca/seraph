# Sandbox VMs

Agents never run code on your computer. Everything they build, install or run happens in an Incus VM.

![Sharing a VM](vm-queue.svg)

- **Desktops.** A VM starts with 1 desktop. Agents add more as they need them, up to its **Max desktops** (5 by default), which you set when you make the VM and can change any time in its Settings.
  - Each desktop has its own Linux user, home folder, screen, browser and demo service.
  - You can watch any desktop in the page, or take it over.
  - Desktops keep their numbers. A new one takes the lowest free number.
- **What agents do there.** They take screenshots, click, type and press keys. They run shell commands, and drive Firefox, which they read as text with numbered elements. They can also lock your mouse and keyboard for a moment.
- **Long runs.** Test suites and big builds go on in the background once they take a while. The agent keeps its desktop and sleeps until the run ends; nobody steps aside.
- **Network.** VMs reach the internet, but not your computer or your local network. You can turn a VM's internet off.
- **Size.** By default a VM gets 8 CPUs, 8 GB of memory (up to 32 GB) and a 128 GB disk. Seraph won't start a VM if that leaves less than 8 GB of memory free.
- **Files.** You push and pull files on a VM's Resources tab. Agents copy files between a VM and their artifacts folder.

## Image

Every new VM starts from the official Ubuntu 24.04 desktop image, `images:ubuntu/24.04/desktop` from the Incus image server. Incus downloads it once and keeps it. Seraph builds no images.

- **What Seraph adds.** Right after a new VM starts, [`sandbox/vm_setup.sh`](../sandbox/vm_setup.sh) puts in what Seraph needs: the X11 desktop that logs in by itself, VNC and noVNC, Firefox, the browser terminals, the user and the demo service. It uses Ubuntu's own packages and Mozilla's repository, and takes a few minutes. Then the VM restarts once.
- **Everything else.** Agents install what a job needs themselves. They have sudo.
- **Older VMs.** VMs made from images Seraph built before keep working as they are.
