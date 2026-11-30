"""One desktop of a VM: look at it, click, type, scroll. Knows nothing about agents.

Everything runs inside the VM through VM.exec, as that desktop's user (the VM object says which desktop,
sandbox/vm.py): scrot takes the screenshots and xdotool moves the mouse and presses keys.
Both need the X11 display of that desktop (the image uses X11, not Wayland): desktop 1's is the logged-in
desktop that x11vnc shows, desktop n's its own TigerVNC screen (:<10+n>). So one agent's clicks and keys never
reach another desktop.

Coordinates are pixels of the VM's screen, the same size as the screenshot.

bash can also put things on that desktop for the user to watch: its commands get on_desktop, which starts a
program or a terminal window there. Long commands (a visible or background bash, a test run) are runs instead
(long_runs.py), shown live in a terminal window (WATCH).

With a tag, every command runs tagged (VM.exec), so VM.kill_tagged(tag) can stop them all,
including a long bash command or typing that is still going on.

    computer = Computer(record.desktop_vm(2), "sandbox-agent-agent_a1b2c3")
    jpeg = computer.screenshot()
    computer.click(400, 300)
    computer.type("hello")
    computer.key("Return")
"""

import base64
import shlex
import subprocess
import time

from sandbox.vm import VM

# Use the display of the desktop the human sees. Desktop 1 (SANDBOX_DESKTOP, set by VM.exec): copy DISPLAY and
# XAUTHORITY from x11vnc, which noVNC shows and which starts inside the desktop session. Desktop n: its own screen.
X11 = (
    'if [ "$SANDBOX_DESKTOP" = 1 ]; then '
    'pid=$(pgrep -o -u "$(id -u)" x11vnc); '
    '[ -n "$pid" ] || { echo "The desktop is not up yet (x11vnc is not running)." >&2; exit 1; }; '
    "export $(tr '\\0' '\\n' < /proc/$pid/environ | grep -E '^(DISPLAY|XAUTHORITY)='); "
    'else '
    'export DISPLAY=":$((10 + SANDBOX_DESKTOP))" XAUTHORITY="$HOME/.Xauthority"; '
    '[ -S "/tmp/.X11-unix/X$((10 + SANDBOX_DESKTOP))" ] || { echo "The desktop is not up yet (its screen is not running)." >&2; exit 1; }; '
    'fi; '
)
# The desktop's display and session bus, for starting windows on it from outside the session (a terminal, an app).
# Unlike X11 it never fails: with no desktop up, DISPLAY stays unset. Only ever inside a subshell or a function, so
# the commands around it (a test suite) still run without a display, as in CI.
DESKTOP_ENV = (
    'if [ "$SANDBOX_DESKTOP" = 1 ]; then '
    'desktop_pid=$(pgrep -o -u "$(id -u)" x11vnc); '
    "[ -z \"$desktop_pid\" ] || export $(tr '\\0' '\\n' < /proc/$desktop_pid/environ | grep -E '^(DISPLAY|XAUTHORITY|DBUS_SESSION_BUS_ADDRESS)='); "
    'elif [ -S "/tmp/.X11-unix/X$((10 + SANDBOX_DESKTOP))" ]; then '
    'export DISPLAY=":$((10 + SANDBOX_DESKTOP))" XAUTHORITY="$HOME/.Xauthority"; '
    'fi; '
    'export XDG_RUNTIME_DIR="/run/user/$(id -u)"; '
    '[ -n "$DBUS_SESSION_BUS_ADDRESS" ] || export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"; '
)
# A long run, live in a terminal window on the desktop for the user to follow: the window shows {log} while the shell
# that runs this lives ($$ is that shell, also in the subshell), then says the run is over and stays until the next
# run with the same {pid} file opens its window (the old one closes then). Each agent has its own pid file, so one
# agent's run never closes another's window. It never fails or holds up the run: with no desktop nothing opens.
WATCH = (
    "( " + DESKTOP_ENV + "kill $(cat {pid} 2>/dev/null) 2>/dev/null; "
    '[ -n "$DISPLAY" ] || exit 0; '
    "watch=\"echo \\$\\$ > {pid}; tail --pid=$$ -n +1 -f {log}; echo; "
    "echo 'Finished. This window closes when the same agent starts its next run.'; exec sleep infinity\"; "
    'if command -v gnome-terminal; then gnome-terminal -- bash -c "$watch"; '
    'elif command -v konsole; then setsid -f konsole -e bash -c "$watch"; '
    'elif command -v xterm; then setsid -f xterm -e bash -c "$watch"; fi '
    ") > /dev/null 2>&1; "
)
# JPEG, not PNG: a PNG of the screen is over 1MB, too big for one message to Claude.
# One file per desktop: /tmp is shared by the VM's desktops, and another desktop's user can't overwrite this one's.
SCREENSHOT_PATH = "/tmp/computer-use-screen-$SANDBOX_DESKTOP.jpg"
SCREENSHOT_QUALITY = 60
# The VMs overview's small picture (preview): its own file, so it never swaps an agent's screenshot.
# scrot writes the small copy next to the full one, with -thumb in its name.
PREVIEW_PATH = "/tmp/computer-use-preview-$SANDBOX_DESKTOP.jpg"
PREVIEW_THUMB_PATH = "/tmp/computer-use-preview-$SANDBOX_DESKTOP-thumb.jpg"
PREVIEW_PERCENT = 25
# bash gives back at most this many bytes of stdout and of stderr: the last ones, where errors
# and summaries are. Cut inside the VM, so a command that prints without end can't fill this
# machine's memory.
OUTPUT_LIMIT = 50_000


class ComputerError(Exception):
    pass


class Computer:
    def __init__(self, vm: VM, tag: str | None = None):
        self.vm = vm
        self.tag = tag

    def check(self) -> None:
        """Raise ComputerError if the VM can't be used now: missing, stopped, starting, ..."""
        status = self.vm.status()
        if status is None:
            raise ComputerError("The VM does not exist anymore.")
        if status != "Running":
            raise ComputerError(f"The VM is not running (it is {status.lower()}). Start it with vm_start if the task needs it.")
        # Running can still mean booting or hung: then commands don't get through.
        try:
            result = self.vm.exec("true", timeout=10, tag=self.tag)
        except subprocess.TimeoutExpired:
            raise ComputerError("The VM is not responding. Wait a bit, look with vm_health, or restart it with vm_restart.")
        if result.returncode != 0:
            raise ComputerError(f"The VM is not responding ({result.stderr.strip()}). It may still be starting up.")

    def screen_size(self) -> tuple[int, int]:
        result = self.vm.exec(f"{X11} xdotool getdisplaygeometry", timeout=30, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not read the screen size: {result.stderr.strip()}")
        width, height = result.stdout.split()
        return int(width), int(height)

    def screenshot(self, quality: int = SCREENSHOT_QUALITY, region: tuple[int, int, int, int] | None = None) -> bytes:
        """The screen as a JPEG. region (x, y, width, height) takes only that part of it.

        Evidence for the user asks for a higher quality, so small text stays readable.
        """
        area = ""
        if region is not None:
            x, y, width, height = region
            area = f"--autoselect {int(x)},{int(y)},{int(width)},{int(height)} "
        command = f"{X11} scrot --overwrite --quality {int(quality)} {area}{SCREENSHOT_PATH} && base64 -w0 {SCREENSHOT_PATH}"
        result = self.vm.exec(command, timeout=30, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not take a screenshot: {result.stderr.strip()}")
        return base64.b64decode(result.stdout)

    def preview(self) -> bytes:
        """A small JPEG of the screen (a quarter of its size), for the VMs overview. Only looks."""
        command = (
            f"{X11} scrot --overwrite --quality {SCREENSHOT_QUALITY} --thumb {PREVIEW_PERCENT} {PREVIEW_PATH} "
            f"&& base64 -w0 {PREVIEW_THUMB_PATH}"
        )
        result = self.vm.exec(command, timeout=15, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not take a picture of the screen: {result.stderr.strip()}")
        return base64.b64decode(result.stdout)

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        """Click at (x, y). button: left, middle or right. count 2 is a double click."""
        buttons = {"left": 1, "middle": 2, "right": 3}
        if button not in buttons:
            raise ComputerError(f"Unknown button {button!r}, use left, middle or right")
        command = f"{X11} xdotool mousemove {int(x)} {int(y)} click --repeat {int(count)} {buttons[button]}"
        result = self.vm.exec(command, timeout=30, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not click: {result.stderr.strip()}")

    def drag(self, x1: int, y1: int, x2: int, y2: int) -> None:
        """Hold the left button at (x1, y1), move to (x2, y2), let go."""
        command = f"{X11} xdotool mousemove {int(x1)} {int(y1)} mousedown 1 mousemove {int(x2)} {int(y2)} mouseup 1"
        result = self.vm.exec(command, timeout=30, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not drag: {result.stderr.strip()}")

    def type(self, text: str) -> None:
        """Type text as if on a keyboard, where the keyboard focus is."""
        result = self.vm.exec(f"{X11} xdotool type --delay 20 -- {shlex.quote(text)}", timeout=300, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not type: {result.stderr.strip()}")

    def key(self, keys: str) -> None:
        """Press a key or combo in xdotool names, e.g. Return, Escape, ctrl+l, ctrl+shift+t."""
        result = self.vm.exec(f"{X11} xdotool key -- {shlex.quote(keys)}", timeout=30, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not press {keys}: {result.stderr.strip()}")

    def scroll(self, x: int, y: int, direction: str, amount: int = 3) -> None:
        """Scroll at (x, y). direction: up, down, left or right. amount: wheel clicks."""
        buttons = {"up": 4, "down": 5, "left": 6, "right": 7}
        if direction not in buttons:
            raise ComputerError(f"Unknown direction {direction!r}, use up, down, left or right")
        command = f"{X11} xdotool mousemove {int(x)} {int(y)} click --repeat {int(amount)} {buttons[direction]}"
        result = self.vm.exec(command, timeout=30, tag=self.tag)
        if result.returncode != 0:
            raise ComputerError(f"Could not scroll: {result.stderr.strip()}")

    def log_out(self) -> None:
        """End the desktop session (open windows close). Browser terminals and what runs in them keep going.
        Only this desktop: the VM's other desktops go on."""
        if self.vm.desktop != 1:
            result = self.vm.exec_root(f"systemctl stop sandbox-desktop-{self.vm.desktop}", timeout=60)
            if result.returncode != 0:
                raise ComputerError(f"Could not log out: {result.stderr.strip()}")
            return
        # The desktop's own login session is the one on seat0 (terminals have none).
        command = (
            "id=$(loginctl list-sessions --no-legend | awk '$4 == \"seat0\" {print $1; exit}'); "
            "[ -n \"$id\" ] || { echo 'Nobody is logged in to the desktop' >&2; exit 3; }; "
            "loginctl terminate-session \"$id\""
        )
        result = self.vm.exec_root(command, timeout=60)
        if result.returncode != 0:
            raise ComputerError(f"Could not log out: {result.stderr.strip()}")

    def log_in(self) -> None:
        """Log the desktop user in again (the login screen does it by itself), and wait until the desktop is up."""
        if self.vm.desktop != 1:
            result = self.vm.exec_root(f"systemctl start sandbox-desktop-{self.vm.desktop}", timeout=60)
            if result.returncode != 0:
                raise ComputerError(f"Could not log in: {result.stderr.strip()}")
            # Its screen is up within seconds; the desktop on it a few seconds after that.
            for _ in range(60):
                if self.vm.exec(f"{X11} xdotool getdisplaygeometry", timeout=30).returncode == 0:
                    time.sleep(5)
                    return
                time.sleep(2)
            raise ComputerError("Logged in, but the desktop did not come up within two minutes.")
        result = self.vm.exec_root("systemctl restart gdm3", timeout=60)
        if result.returncode != 0:
            raise ComputerError(f"Could not log in: {result.stderr.strip()}")
        try:
            self.vm.wait_ready(timeout=180)
        except Exception as error:
            raise ComputerError(f"Logged in, but the desktop did not come up: {error}")

    def bash(self, command: str, timeout: float = 600) -> str:
        """Run a shell command as the desktop user. Returns what it printed and its exit code.

        The command can use on_desktop to start something on the desktop the user watches, e.g.
        `on_desktop nohup python app.py > ~/app.log 2>&1 &`.
        """
        desktop = f"on_desktop() {{ ( {DESKTOP_ENV}\"$@\" ) }}; "
        # Its output goes to two files first, and only their ends come back. Not through pipes: a program the command
        # leaves running in the background (a server, `on_desktop nohup ... &`) kept those open, and the call waited for it
        # until its timeout. The files are in memory (/dev/shm), so a full disk doesn't stop the command that frees it. In
        # a subshell, so an exit in the command still leaves the output to read. The newline ends a comment on the
        # command's last line.
        capped = (
            f'{desktop}out=$(mktemp -p /dev/shm); err=$(mktemp -p /dev/shm); ( {command}\n) > "$out" 2> "$err"; code=$?; '
            f'tail -c {OUTPUT_LIMIT} "$out"; tail -c {OUTPUT_LIMIT} "$err" >&2; rm -f "$out" "$err"; exit $code'
        )
        result = self.vm.exec(capped, timeout=timeout, tag=self.tag)
        stdout = result.stdout
        stderr = result.stderr
        if len(stdout.encode()) >= OUTPUT_LIMIT:
            stdout = f"[cut: only the last {OUTPUT_LIMIT} bytes]\n{stdout}"
        if len(stderr.encode()) >= OUTPUT_LIMIT:
            stderr = f"[cut: only the last {OUTPUT_LIMIT} bytes]\n{stderr}"
        return f"exit code {result.returncode}\n--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}"
