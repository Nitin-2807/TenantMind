"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { QueriesByDay, QueriesByUser } from "@/lib/types";

interface UsageBreakdownProps {
  queriesByDay: QueriesByDay[];
  queriesByUser: QueriesByUser[];
  /**
   * `user_id` -> email, from the users list. The usage endpoint only returns ids,
   * so without this the table would show raw UUIDs. Optional: when the list
   * could not be loaded, a shortened id is shown instead.
   */
  userEmails?: Record<string, string>;
}

interface Row {
  key: string;
  label: string;
  count: number;
}

const dayFormatter = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

function formatDay(value: string): string {
  // The API sends calendar dates (YYYY-MM-DD) in UTC; format them in UTC so the
  // label never shifts by a day in a timezone west of Greenwich.
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) ? value : dayFormatter.format(parsed);
}

function userLabel(entry: QueriesByUser, userEmails: Record<string, string> | undefined): string {
  if (entry.email) return entry.email;
  if (!entry.user_id) return "Unknown user";
  const email = userEmails?.[entry.user_id];
  if (email) return email;
  // The id is not in the current users list: the account was removed, or the
  // list could not be loaded. Either way a short id beats a full UUID.
  return userEmails ? `Former user (${entry.user_id.slice(0, 8)})` : entry.user_id.slice(0, 8);
}

function BreakdownCard({
  title,
  labelHeading,
  rows,
  emptyMessage,
}: {
  title: string;
  labelHeading: string;
  rows: Row[];
  emptyMessage: string;
}) {
  const max = rows.reduce((highest, row) => Math.max(highest, row.count), 0);
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      {rows.length === 0 ? (
        <CardContent>
          <p className="text-sm text-muted">{emptyMessage}</p>
        </CardContent>
      ) : (
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="border-b border-border bg-surface">
                <tr>
                  <th
                    scope="col"
                    className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-muted"
                  >
                    {labelHeading}
                  </th>
                  <th
                    scope="col"
                    className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-muted"
                  >
                    Questions
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rows.map((row) => (
                  <tr key={row.key}>
                    <td className="px-4 py-3 text-sm text-foreground">
                      <span className="block truncate">{row.label}</span>
                      <span
                        aria-hidden="true"
                        className="mt-1.5 block h-1.5 rounded-full bg-primary/70"
                        style={{ width: `${max > 0 ? Math.max(4, (row.count / max) * 100) : 0}%` }}
                      />
                    </td>
                    <td className="px-4 py-3 text-right text-sm font-medium tabular-nums text-foreground">
                      {row.count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      )}
    </Card>
  );
}

export function UsageBreakdown({ queriesByDay, queriesByUser, userEmails }: UsageBreakdownProps) {
  // Newest day first: recent days are the ones an administrator checks.
  const dayRows: Row[] = [...queriesByDay]
    .sort((a, b) => b.date.localeCompare(a.date))
    .map((entry) => ({ key: entry.date, label: formatDay(entry.date), count: entry.count }));
  // Busiest user first.
  const userRows: Row[] = [...queriesByUser]
    .sort((a, b) => b.count - a.count)
    .map((entry, index) => ({
      key: entry.user_id ?? entry.email ?? String(index),
      label: userLabel(entry, userEmails),
      count: entry.count,
    }));

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <BreakdownCard
        title="Questions by day"
        labelHeading="Day"
        rows={dayRows}
        emptyMessage="No daily breakdown yet — question history is empty."
      />
      <BreakdownCard
        title="Questions by user"
        labelHeading="User"
        rows={userRows}
        emptyMessage="No user breakdown yet — question history is empty."
      />
    </div>
  );
}
