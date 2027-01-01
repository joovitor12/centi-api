# Centi

Centi is a personal assistant that lives in a Slack direct message: it keeps the user's calendar, inbox, notes and reminders, and sends them messages on its own.

## Language

### Nudges

**Nudge**:
A message Centi sends on its own, without being asked. Every **Reminder**, **Briefing**, **Chase**, **Evening summary**, **Meeting prep**, **Meeting notes**, **Newsletter**, **Inbox summary** and **Job digest** is a Nudge.
_Avoid_: notification, push, proactive message

**Reminder**:
A **Nudge** the user asked for, sent at an exact date and time.
_Avoid_: ping, alarm

**Briefing**:
The morning **Nudge**, sent at **Briefing time**: today's calendar, today's **Reminders**, the **Notes** due today and the other open **Notes**.
_Avoid_: morning summary, daily report

**Chase**:
A **Nudge** listing **Notes** that became due after today's **Briefing** went out.
_Avoid_: follow-up, nag

**Evening summary**:
The evening **Nudge**, sent at **Evening time**: open **Notes**, **Notes** due today or tomorrow, and tomorrow's calendar.
_Avoid_: evening briefing, daily wrap-up

**Meeting prep**:
A **Nudge** sent shortly before a calendar event, with who is in it, how to join, and what **Memory** holds about it.

**Meeting notes**:
A **Nudge** sent after a calendar event ends, asking a question that fits that event. Each action the user names is saved as a **Note**. A durable fact is stored in **Memory** only when it is a fact rather than a task.

**Newsletter**:
A PDF **Nudge** about one **Theme** for one day, written from that day's headlines and the article text that could be read.
_Avoid_: digest

**Inbox summary**:
A **Nudge** summarizing the last day's inbox mail, leaving out promotions and social mail.
_Avoid_: digest, mail digest

**Job digest**:
A **Nudge** listing remote AI Engineer and Forward Deployed Engineer jobs, ranked against the stored matching profile. Sources are Adzuna, Get on Board, Remotive, Himalayas, and We Work Remotely worldwide listings, plus the official Greenhouse, Lever, or Ashby posting when a listing points there, including when a We Work Remotely page points there and the RSS link stays on weworkremotely.com. It lists links only and does not apply. A listing already posted in a Job digest is not posted again. Remote worldwide, LATAM, and remote USD roles he can apply to from Recife stay, including LATAM country lists that include Brazil and Brazil-wide remote roles with no city lock. A listing is omitted when the page says it is not available in his region, the posting or applicant location requirements lock the role to a country that excludes him, a We Work Remotely `Anywhere in the World` label sits on a USA, Canada, or other country lock such as `Remote - USA`, `Remote - Canada`, or a title ending in `- Canada`, a residence lock names countries that exclude Brazil, hybrid offices exclude Recife, the role requires U.S. citizenship or a TS/SCI clearance, the role is locked to a Brazil city, or pay is BRL-only.
_Avoid_: job newsletter, LinkedIn digest

**Expiry**:
The moment after which an undelivered **Nudge** is dropped instead of sent: midnight for a daily **Nudge** and for **Meeting notes**, the event start for a **Meeting prep**, never for a **Reminder**.

### Times

**Briefing time**:
The user's daily clock time for the **Briefing**.

**Evening time**:
The user's daily clock time for the **Evening summary**.

**Digest time**:
The user's daily clock time for the **Newsletters**, the **Inbox summary** and the **Job digest**.
_Avoid_: newsletter time

**Home time zone**:
The time zone every clock time is read in: America/Sao_Paulo.

### What the user keeps

**Note**:
A task with no clock time that stays open until the user finishes it. It may have a due day.
_Avoid_: todo, loose note

**Theme**:
A subject the user wants a daily **Newsletter** about.
_Avoid_: interest, subject, topic

**Memory**:
Durable facts and preferences about the user that Centi recalls in conversation and in **Meeting preps**.
_Avoid_: notes (for facts)

**Matching profile**:
The stored roles, seniority, years of experience, remote regions, languages and skills used to rank the **Job digest**. It holds no contact details.
