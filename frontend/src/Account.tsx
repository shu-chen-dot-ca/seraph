/*
Settings → Account: your GitHub account, the one the app sends pull requests and comments as
(github_searcher/github_account.py), by its classic token. GET /api/github_account each time Settings opens, and on the
"github-account" window event. The token itself never comes back.
- Connected: your picture, "@login" (a link to the profile), the token's scopes, and Disconnect (DELETE
  /api/github_account).
- Not connected: a field for the token, Connect (PUT /api/github_account, which checks it with GitHub first), and New
  classic token (GitHub's form, with the scopes the app needs).
Connecting or disconnecting sends the "github-account" event, so the header shows who it is.
scrollTo: Settings was opened on Account (from the header), so the dialog scrolls to it.
*/

import { Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, type GithubAccountStatus } from "@/live";

// GitHub's form for a new classic token, with what the app needs (github_searcher/secret_vault.py ACCOUNT_TOKEN_URL).
const NEW_TOKEN_URL = "https://github.com/settings/tokens/new?scopes=repo,workflow,read:org,gist,notifications,user,delete_repo&description=Seraph";

export default function Account(props: { open: boolean; scrollTo: boolean }) {
  const sectionRef = useRef<HTMLElement>(null);
  const [account, setAccount] = useState<GithubAccountStatus | null>(null);
  const [error, setError] = useState("");
  const [token, setToken] = useState("");
  // The button whose request is on its way: "connect" or "disconnect".
  const [busy, setBusy] = useState("");

  useEffect(() => {
    if (!props.open) {
      return;
    }
    let stopped = false;
    function load() {
      api<GithubAccountStatus>("/api/github_account")
        .then((data) => {
          if (!stopped) {
            setAccount(data);
          }
        })
        .catch((err) => {
          if (!stopped) {
            setError(`Could not load the GitHub account: ${err instanceof Error ? err.message : err}`);
          }
        });
    }
    load();
    window.addEventListener("github-account", load);
    return () => {
      stopped = true;
      window.removeEventListener("github-account", load);
    };
  }, [props.open]);

  useEffect(() => {
    if (props.open && props.scrollTo && sectionRef.current !== null) {
      sectionRef.current.scrollIntoView({ block: "start" });
    }
  }, [props.open, props.scrollTo]);

  async function connect() {
    setBusy("connect");
    setError("");
    try {
      const data = await api<GithubAccountStatus>("/api/github_account", { method: "PUT", body: { token: token } });
      setAccount(data);
      setToken("");
      window.dispatchEvent(new Event("github-account"));
      toast.success(`Connected as @${data.login}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
    setBusy("");
  }

  async function disconnect() {
    setBusy("disconnect");
    setError("");
    try {
      setAccount(await api<GithubAccountStatus>("/api/github_account", { method: "DELETE" }));
      window.dispatchEvent(new Event("github-account"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
    setBusy("");
  }

  return (
    <section ref={sectionRef} className="scroll-mt-4">
      <div className="mb-2 font-medium">Account</div>
      {error !== "" && <p className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-1.5 text-destructive">{error}</p>}
      {account === null && error === "" && (
        <div className="flex items-center gap-2 text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" /> Loading…
        </div>
      )}

      {account !== null && account.connected && (
        <div className="flex items-center gap-2">
          <img src={`https://github.com/${account.login}.png?size=40`} alt="" className="size-5 rounded-full" />
          <a href={`https://github.com/${account.login}`} target="_blank" rel="noreferrer" className="font-medium hover:underline">
            @{account.login}
          </a>
          <span className="min-w-0 truncate text-xs text-muted-foreground">{(account.scopes ?? []).join(", ")}</span>
          <Button variant="outline" size="sm" className="ml-auto" onClick={disconnect} disabled={busy !== ""}>
            {busy === "disconnect" && <Loader2 className="animate-spin" />}
            Disconnect
          </Button>
        </div>
      )}

      {account !== null && !account.connected && (
        <div className="space-y-2">
          <div className="flex items-center gap-1.5">
            <Input
              className="min-w-0 flex-1 font-mono text-xs"
              placeholder="GitHub token"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={token}
              onChange={(event) => setToken(event.target.value)}
            />
            <Button size="sm" onClick={connect} disabled={token.trim() === "" || busy !== ""}>
              {busy === "connect" && <Loader2 className="animate-spin" />}
              Connect
            </Button>
          </div>
          <a href={NEW_TOKEN_URL} target="_blank" rel="noreferrer" className="text-xs text-primary hover:underline">
            New classic token
          </a>
        </div>
      )}
    </section>
  );
}
