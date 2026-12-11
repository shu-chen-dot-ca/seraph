/*
The New VM dialog: a name, the system it is made from (read-only), CPUs, memory, disk and max desktops, each any whole
number in its range. CPUs go up to this computer's own. Memory and disk go up to what a new VM may get right now
(memory_gb_max_now, disk_gb_max_now: what is free when the dialog opens, less what must stay free), and start at their
defaults or at that, when it is less. When even the least a VM needs doesn't fit, the range reads "48 needed, 16
available" and Create stays off. The VM starts
with one desktop, and agents (or you, with the + above it) add more up to max desktops; it can be changed at any time
in the VM's Settings. Each desktop has its own screen, mouse, keyboard and home folder, so that many agents can work
in the VM at the same time; each one also takes some memory (about 1 GB with its browser).

The ranges and defaults come from GET /api/vms/options (they live in sandbox/vms.py), including the first free
name (vm1, vm2, ...). POST /api/vms answers at once with status "creating"; the VM shows up in the list
right away through the live feed, and becomes "running" after a few minutes (Incus downloads the system the first
time, and the backend puts the little the app needs on top). A new VM is empty: agents install and clone what they
need. The system is the official Ubuntu every new VM is made from (the live feed's images topic, sandbox/vm.py
IMAGE_NAME).
*/

import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, useLive, type VMOptions } from "@/live";

export default function NewVMDialog(props: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [options, setOptions] = useState<VMOptions | null>(null);
  const [name, setName] = useState("");
  const imagesData = useLive("images");
  const [cpus, setCpus] = useState("");
  const [memory, setMemory] = useState("");
  const [disk, setDisk] = useState("");
  const [maxDesktops, setMaxDesktops] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Every time the dialog opens: fresh defaults (the next free name changes as VMs are made).
  useEffect(() => {
    if (!props.open) {
      return;
    }
    let stopped = false;
    setOptions(null);
    setError("");
    setBusy(false);
    api<VMOptions>("/api/vms/options")
      .then((answer) => {
        if (stopped) {
          return;
        }
        setOptions(answer);
        setName(answer.next_name);
        setCpus(String(answer.cpus_default));
        setMemory(String(Math.min(answer.memory_gb_default, answer.memory_gb_max_now)));
        setDisk(String(Math.min(answer.disk_gb_default, answer.disk_gb_max_now)));
        setMaxDesktops(String(answer.max_desktops_default));
      })
      .catch((err) => {
        if (!stopped) {
          setError(`Could not load the VM options: ${err instanceof Error ? err.message : err}`);
        }
      });
    return () => {
      stopped = true;
    };
  }, [props.open]);

  const cpusNumber = Number(cpus);
  const cpusValid = options !== null && Number.isInteger(cpusNumber) && cpusNumber >= options.cpus_min && cpusNumber <= options.cpus_max;
  const memoryNumber = Number(memory);
  const memoryValid = options !== null && Number.isInteger(memoryNumber) && memoryNumber >= options.memory_gb_min && memoryNumber <= options.memory_gb_max_now;
  const diskNumber = Number(disk);
  const diskValid = options !== null && Number.isInteger(diskNumber) && diskNumber >= options.disk_gb_min && diskNumber <= options.disk_gb_max_now;
  const maxDesktopsNumber = Number(maxDesktops);
  const maxDesktopsValid = options !== null && Number.isInteger(maxDesktopsNumber) && maxDesktopsNumber >= 1 && maxDesktopsNumber <= options.max_desktops_max;
  const nameValid = /^[a-z][a-z0-9-]{0,30}$/.test(name);

  async function submit() {
    if (options === null || !nameValid || !cpusValid || !memoryValid || !diskValid || !maxDesktopsValid || busy) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api("/api/vms", {
        method: "POST",
        body: { name: name, cpus: cpusNumber, memory_gb: memoryNumber, disk_gb: diskNumber, max_desktops: maxDesktopsNumber },
      });
      toast.success(`Creating ${name}. It takes a few minutes.`);
      props.onOpenChange(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className="sm:max-w-md" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>New VM</DialogTitle>
        </DialogHeader>

        {options === null && error === "" && (
          <div className="flex items-center gap-2 text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" /> Loading…
          </div>
        )}

        {options !== null && (
          <form
            className="grid grid-cols-[96px_minmax(0,1fr)] items-center gap-x-3 gap-y-2"
            onSubmit={(event) => {
              event.preventDefault();
              submit();
            }}
          >
            <label htmlFor="new-vm-name" className="text-muted-foreground">
              Name
            </label>
            <Input
              id="new-vm-name"
              value={name}
              spellCheck={false}
              autoFocus
              aria-invalid={!nameValid}
              onChange={(event) => setName(event.target.value.trim().toLowerCase())}
            />
            {!nameValid && (
              <p className="col-start-2 text-xs text-destructive">Lowercase letters, digits and dashes; starts with a letter.</p>
            )}

            <label className="text-muted-foreground">System</label>
            <span className="truncate">{imagesData.image}</span>

            <label htmlFor="new-vm-cpus" className="text-muted-foreground">
              CPUs
            </label>
            <div className="flex items-center gap-2">
              <Input
                id="new-vm-cpus"
                type="number"
                className="w-28"
                min={options.cpus_min}
                max={options.cpus_max}
                value={cpus}
                aria-invalid={!cpusValid}
                onChange={(event) => setCpus(event.target.value)}
              />
              <span className="text-muted-foreground">
                ({options.cpus_min} to {options.cpus_max})
              </span>
            </div>

            <label htmlFor="new-vm-memory" className="text-muted-foreground">
              Memory
            </label>
            <div className="flex items-center gap-2">
              <Input
                id="new-vm-memory"
                type="number"
                className="w-28"
                min={options.memory_gb_min}
                max={options.memory_gb_max_now}
                value={memory}
                aria-invalid={!memoryValid}
                onChange={(event) => setMemory(event.target.value)}
              />
              <span className="text-muted-foreground">
                {options.memory_gb_max_now >= options.memory_gb_min && `GB (${options.memory_gb_min} to ${options.memory_gb_max_now})`}
                {options.memory_gb_max_now < options.memory_gb_min && `GB (${options.memory_gb_min} needed, ${options.memory_gb_max_now} available)`}
              </span>
            </div>

            <label htmlFor="new-vm-disk" className="text-muted-foreground">
              Disk
            </label>
            <div className="flex items-center gap-2">
              <Input
                id="new-vm-disk"
                type="number"
                className="w-28"
                min={options.disk_gb_min}
                max={options.disk_gb_max_now}
                value={disk}
                aria-invalid={!diskValid}
                onChange={(event) => setDisk(event.target.value)}
              />
              <span className="text-muted-foreground">
                {options.disk_gb_max_now >= options.disk_gb_min && `GB (${options.disk_gb_min} to ${options.disk_gb_max_now})`}
                {options.disk_gb_max_now < options.disk_gb_min && `GB (${options.disk_gb_min} needed, ${options.disk_gb_max_now} available)`}
              </span>
            </div>

            <label htmlFor="new-vm-max-desktops" className="text-muted-foreground">
              Max desktops
            </label>
            <div className="flex items-center gap-2">
              <Input
                id="new-vm-max-desktops"
                type="number"
                className="w-28"
                min={1}
                max={options.max_desktops_max}
                value={maxDesktops}
                aria-invalid={!maxDesktopsValid}
                onChange={(event) => setMaxDesktops(event.target.value)}
              />
              <span className="text-muted-foreground">agents at once (1 to {options.max_desktops_max})</span>
            </div>
            {/* Lets Enter in a field submit the form. */}
            <button type="submit" className="hidden" />
          </form>
        )}

        {error !== "" && <p className="text-destructive">{error}</p>}

        <DialogFooter>
          <Button variant="outline" onClick={() => props.onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={options === null || !nameValid || !cpusValid || !memoryValid || !diskValid || !maxDesktopsValid || busy}>
            {busy && <Loader2 className="animate-spin" />}
            Create
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
