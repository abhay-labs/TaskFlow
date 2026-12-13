import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import { getNotificationMeta } from "@/features/notifications/notificationMeta";
import { ApiRequestError } from "@/services/api-client";
import { stage5dApi } from "@/services/stage5d-api";
import {
  NOTIFICATION_EVENT_TYPE_LIST,
  type NotificationEventType,
  type NotificationEventsMap,
} from "@/types/stage5d";

export function NotificationPreferencesPage() {
  const { activeOrgId } = useAuth();
  const queryClient = useQueryClient();

  const [inAppEnabled, setInAppEnabled] = useState(true);
  const [emailEnabled, setEmailEnabled] = useState(true);
  const [eventsState, setEventsState] = useState<NotificationEventsMap | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const prefQuery = useQuery({
    queryKey: ["notification-preferences", activeOrgId],
    queryFn: () => stage5dApi.getNotificationPreferences(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  useEffect(() => {
    if (prefQuery.data) {
      setInAppEnabled(prefQuery.data.in_app_enabled);
      setEmailEnabled(prefQuery.data.email_enabled);
      setEventsState(prefQuery.data.events);
    }
  }, [prefQuery.data]);

  const updateMutation = useMutation({
    mutationFn: () =>
      stage5dApi.updateNotificationPreferences(activeOrgId!, {
        in_app_enabled: inAppEnabled,
        email_enabled: emailEnabled,
        events: eventsState ?? {},
      }),
    onSuccess: (updated) => {
      setSaveError(null);
      setSavedNotice("Notification preferences saved.");
      setInAppEnabled(updated.in_app_enabled);
      setEmailEnabled(updated.email_enabled);
      setEventsState(updated.events);
      queryClient.setQueryData(["notification-preferences", activeOrgId], updated);
    },
    onError: (err) => {
      setSavedNotice(null);
      setSaveError(err instanceof ApiRequestError ? err.message : "Failed to save preferences.");
    },
  });

  function toggleEventChannel(
    evt: NotificationEventType,
    channel: "in_app" | "email",
    checked: boolean,
  ) {
    setSavedNotice(null);
    setEventsState((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        [evt]: {
          ...prev[evt],
          [channel]: checked,
        },
      };
    });
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSavedNotice(null);
    setSaveError(null);
    updateMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Notification Preferences</h1>
          <p className="text-sm text-muted-foreground">
            Control which workspace events deliver real-time in-app alerts and outbound emails.
          </p>
        </div>
        <Link to="/notifications">
          <Button type="button" variant="outline" size="sm">
            Back to Notification Center
          </Button>
        </Link>
      </div>

      {prefQuery.error && (
        <div className="rounded-md border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {prefQuery.error instanceof ApiRequestError
            ? prefQuery.error.message
            : "Unable to load notification preferences."}
        </div>
      )}

      {saveError && (
        <div className="rounded-md border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {saveError}
        </div>
      )}

      {savedNotice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
          {savedNotice}
        </div>
      )}

      {prefQuery.isLoading || !eventsState ? (
        <Card>
          <CardContent className="p-8 text-center text-sm text-muted-foreground">
            Loading notification preferences...
          </CardContent>
        </Card>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Delivery Channels</CardTitle>
              <p className="text-sm text-muted-foreground">
                Master switches apply across all event categories in the active organization.
              </p>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border bg-card p-3.5 hover:bg-muted/35">
                <input
                  type="checkbox"
                  checked={inAppEnabled}
                  onChange={(e) => {
                    setSavedNotice(null);
                    setInAppEnabled(e.target.checked);
                  }}
                  className="mt-1 h-4 w-4 rounded border-input accent-primary"
                />
                <div>
                  <span className="block text-sm font-medium text-foreground">
                    In-app notifications
                  </span>
                  <span className="text-xs text-muted-foreground">
                    Show bell alerts and real-time updates in TaskFlow.
                  </span>
                </div>
              </label>

              <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border bg-card p-3.5 hover:bg-muted/35">
                <input
                  type="checkbox"
                  checked={emailEnabled}
                  onChange={(e) => {
                    setSavedNotice(null);
                    setEmailEnabled(e.target.checked);
                  }}
                  className="mt-1 h-4 w-4 rounded border-input accent-primary"
                />
                <div>
                  <span className="block text-sm font-medium text-foreground">
                    Email notifications
                  </span>
                  <span className="text-xs text-muted-foreground">
                    Send SMTP email notifications to your verified account address.
                  </span>
                </div>
              </label>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Event Subscriptions</CardTitle>
              <p className="text-sm text-muted-foreground">
                Customize in-app and email alerts per workspace activity category.
              </p>
            </CardHeader>
            <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-y border-border bg-muted/50 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    <tr>
                      <th className="px-4 py-3">Notification Category</th>
                      <th className="px-4 py-3 text-center">In-App</th>
                      <th className="px-4 py-3 text-center">Email</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {NOTIFICATION_EVENT_TYPE_LIST.map((evt) => {
                      const meta = getNotificationMeta(evt);
                      const cfg = eventsState[evt] ?? { in_app: true, email: true };
                      return (
                        <tr key={evt}>
                          <td className="px-4 py-3">
                            <p className="font-medium text-foreground">{meta.label}</p>
                            <p className="text-xs text-muted-foreground">{meta.description}</p>
                          </td>
                          <td className="px-4 py-3 text-center">
                            <input
                              type="checkbox"
                              aria-label={`${meta.label} in-app notifications`}
                              checked={cfg.in_app}
                              disabled={!inAppEnabled}
                              onChange={(e) =>
                                toggleEventChannel(evt, "in_app", e.target.checked)
                              }
                              className="h-4 w-4 rounded border-input accent-primary"
                            />
                          </td>
                          <td className="px-4 py-3 text-center">
                            <input
                              type="checkbox"
                              aria-label={`${meta.label} email notifications`}
                              checked={cfg.email}
                              disabled={!emailEnabled}
                              onChange={(e) =>
                                toggleEventChannel(evt, "email", e.target.checked)
                              }
                              className="h-4 w-4 rounded border-input accent-primary"
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="flex justify-end border-t border-border px-4 py-3">
                <Button type="submit" disabled={updateMutation.isPending}>
                  {updateMutation.isPending ? "Saving..." : "Save Preferences"}
                </Button>
              </div>
            </CardContent>
          </Card>
        </form>
      )}
    </div>
  );
}
