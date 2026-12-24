# State machines in the Agent Console

Each table lists the states, the events that leave them, and what the reader sees.
`src/lib/status.ts` holds the word, colour and icon for every stored state. Screens
use `Status` from `src/components/ui.tsx` to show one.

## Service connection

`src/api/connection.ts` holds the union and its reducer. `src/api/provider.tsx`
sends the events. A check runs at start, after a delay that grows with each failure,
on window focus, when the browser comes online, and on **Retry connection**.

| State | Leaves on | What the reader sees |
| --- | --- | --- |
| `connecting` | answered, failed | "Connecting" in the top bar and a banner. No screen opens yet. |
| `connected` | failed | "Live service". Sending is allowed. A notice names a workspace change until it is dismissed. |
| `reconnecting` | answered, failed again, 401 or 403 | A banner with the last contact and a retry. Loaded results stay readable. Sending is off. |
| `unreachable` | answered, 401 or 403 | "Service not reachable yet." with the time of the next check and a retry. No screen opens until the service answers once. |
| `refused` | answered, identity switched | "Access refused". Loaded results are dropped, because the service no longer accepts the identity. |

`retryAt` is absent while a check is under way, and **Retry connection** is off then.

## Thread and activity

The service owns the thread state: `running`, `awaiting_human`, `answered`,
`insufficient_evidence`, `refused` or `failed`. The first two are active, so their events
are streamed. An answer the audit qualified shows as "Qualified" in every list.
`src/api/activity.ts` holds the stream for the open thread.

| Stream state | Leaves on | What the reader sees |
| --- | --- | --- |
| `loading` | recorded, stopped | "Loading" on an ended thread. |
| `connecting` | live, reconnecting, stopped | "Connecting" on an active thread. |
| `live` | reconnecting, stopped, thread ends | "Live". New events refresh the thread, lists and results they affect. |
| `reconnecting` | live, stopped | "Reconnecting". It resumes after the last event received. |
| `paused` | connection returns | "Paused" while the service connection is down. |
| `recorded` | thread becomes active | "Recorded", with every event. |
| `stopped` | thread, identity or connection changes | "Stopped" with the reason. |

Opening another thread clears the events and closes the previous stream. A question is sent
once: the composer stays locked until the service answers, and keeps the text if it refuses.
A page that is reopened while its question is sending shows it as being submitted, and opens
the thread when it is accepted. A reader who has moved on stays where they are.

## Decisions

`DecisionForm` in `src/screens/Approvals.tsx`. The same card appears on Approvals, in a
thread and in the Results explorer.

| Phase | Leaves on | What the reader sees |
| --- | --- | --- |
| `deciding` | edit, submit | The decisions this card allows. A problem with the last attempt appears above them. |
| `editing` | submit, cancel | The run specification. Approve and Reject are hidden, so only the edited text can be sent. |
| `submitting` | recorded, closed, deciding or editing | Every control is off. A refused request returns to the previous phase with the text kept. |
| `recorded` | card leaves the list | "Decision recorded". No further decision can be sent. |
| `closed` | card leaves the list | The reason, such as another person deciding first (404 or 409). |

A role that cannot decide sees who can, with no controls. A card with no allowed decisions
is waiting for a job and says so. The service checks every decision again.

## Review

One released answer is open at a time. It stays open when the queue refreshes.

| State | Leaves on | What the reader sees |
| --- | --- | --- |
| Blocked | role or user changes | The reason: the role is not reviewer, or the reviewer asked the question. Scores are off. |
| Scoring | submit | The rubric and what is still missing. Keys 1 to 5 score, and Ctrl+Enter records. Recording is off until nothing is missing and the service is connected. |
| Recording | recorded, refused | "Recording…". Scores and keys are off. |
| Recorded | another answer opened | "Review recorded" on that answer only. |

## Tuning experiments

| State | Leaves on | What the reader sees |
| --- | --- | --- |
| Not started | submit | The form for an admin. Other roles see who can start one. |
| Running | completed, failed | "Evaluation running…". The console checks every 0.7 seconds. |
| Completed | another experiment chosen | The comparison, or a note that none was recorded. |
| Failed | another experiment chosen | The message, or a note that none was recorded. |

Changing the setting clears the last error. The list is read again when an experiment ends.

## Runs and jobs

Runs do not change after they are written, so the catalogue has only loading, empty, error
and loaded states. A job moves through `queued`, `awaiting_approval`, `validating`,
`compiling`, `projecting` and `ingesting`. It ends as `completed`, `failed`, `cancelled` or
`timed_out`. Jobs are read every 4 seconds while one is active and every 30 seconds
otherwise. An ended job never shows an earlier stage.

## Identity

| State | Leaves on | What the reader sees |
| --- | --- | --- |
| Signed in | switch, sign out, 30 minutes idle | The user and role in the top bar. |
| Signed out | notice dismissed, identity switched | The default identity, and a notice that says whether the reader or the idle limit ended the session. |

A switch or sign-out clears drafts and cached results, closes streams and loads again as the
new identity. **Switch identity** is off until the user or role changes. The idle limit
counts edits to a draft and identity changes, not reading or scrolling.
