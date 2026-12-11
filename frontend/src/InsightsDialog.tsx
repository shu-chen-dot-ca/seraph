/*
The Insights dialog, from the Insights card on the Dashboard: how your pull requests did, per repository
(github_searcher/pr_outcomes.py), from GET /api/insights each time it opens. One table: Repository (opens it on GitHub
in a new tab), Merged, Open, Closed (without a merge), Time to merge (the median from opened to merged: "14 h", "2.3 d"),
Review rounds (the median of the merged ones: someone else reviewed or commented, then we pushed), Reverted and Follow-up
fixes (how many of the merged ones a later change reverted, or had to fix, in the 90 days after their merge). Total
first, then the repositories, the most merged first. "–" where there is nothing to take a median of.
*/

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/live";
import { cn } from "@/lib/utils";

// A repository's row, or the total's (repo null).
type InsightsRow = {
  repo: string | null;
  merged: number;
  open: number;
  closed: number;
  median_hours_to_merge: number | null;
  median_rounds: number | null;
  reverted: number;
  follow_ups: number;
  revert_rate: number | null;
};
export type Insights = { rows: InsightsRow[]; total: InsightsRow };

export default function InsightsDialog(props: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [insights, setInsights] = useState<Insights | null>(null);

  useEffect(() => {
    if (!props.open) {
      return;
    }
    let stopped = false;
    api<Insights>("/api/insights")
      .then((data) => {
        if (!stopped) {
          setInsights(data);
        }
      })
      .catch((err) => toast.error(`Could not load insights: ${err instanceof Error ? err.message : err}`));
    return () => {
      stopped = true;
    };
  }, [props.open]);

  const th = "sticky top-0 z-10 h-8 border-b bg-popover px-3 text-left text-xs font-medium text-muted-foreground";
  const number = "w-24 text-right";
  const td = "border-b px-3 py-2";
  const rows = insights === null ? [] : [insights.total, ...insights.rows];

  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className="gap-0 p-0 sm:max-w-6xl" aria-describedby={undefined}>
        <DialogTitle className="px-4 pt-4 pb-3">Insights</DialogTitle>
        <div className="max-h-[75vh] overflow-auto border-t">
          {insights === null && <div className="p-4 text-muted-foreground">Loading…</div>}
          {insights !== null && insights.rows.length === 0 && <div className="p-4 text-muted-foreground">No pull requests.</div>}
          {insights !== null && insights.rows.length > 0 && (
            <table className="w-full min-w-[960px] table-fixed">
              <thead>
                <tr>
                  <th className={th}>Repository</th>
                  <th className={cn(th, number)}>Merged</th>
                  <th className={cn(th, number)}>Open</th>
                  <th className={cn(th, number)}>Closed</th>
                  <th className={cn(th, "w-32 text-right")}>Time to merge</th>
                  <th className={cn(th, "w-32 text-right")}>Review rounds</th>
                  <th className={cn(th, number)}>Reverted</th>
                  <th className={cn(th, "w-36 text-right")}>Follow-up fixes</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  // "<1 h", "14 h", then days: "2.3 d".
                  const hours = row.median_hours_to_merge;
                  let time = "–";
                  if (hours !== null && hours < 1) {
                    time = "<1 h";
                  } else if (hours !== null && hours < 24) {
                    time = `${Math.round(hours)} h`;
                  } else if (hours !== null) {
                    time = `${(hours / 24).toFixed(1)} d`;
                  }
                  return (
                    <tr key={row.repo ?? ""} className={cn("[&:last-child>td]:border-b-0", row.repo === null && "font-medium")}>
                      <td className={cn(td, "truncate")}>
                        {row.repo === null && "Total"}
                        {row.repo !== null && (
                          <a href={`https://github.com/${row.repo}`} target="_blank" rel="noreferrer" className="hover:underline">
                            {row.repo}
                          </a>
                        )}
                      </td>
                      <td className={cn(td, "text-right tabular-nums")}>{row.merged}</td>
                      <td className={cn(td, "text-right tabular-nums")}>{row.open}</td>
                      <td className={cn(td, "text-right tabular-nums")}>{row.closed}</td>
                      <td className={cn(td, "text-right tabular-nums")}>{time}</td>
                      <td className={cn(td, "text-right tabular-nums")}>{row.median_rounds === null ? "–" : row.median_rounds}</td>
                      <td className={cn(td, "text-right tabular-nums", row.reverted > 0 && "text-destructive")}>{row.reverted}</td>
                      <td className={cn(td, "text-right tabular-nums", row.follow_ups > 0 && "text-warn")}>{row.follow_ups}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
