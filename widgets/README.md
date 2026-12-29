# Widgets

A phone home-screen widget that puts Noggin one tap away. Android first, iOS possibly later.

## What the widget does

One pager with three parts:

1. **Today's calendar.** Upcoming calendar events for today.
2. **Capacities notes.** Add a quick note and look up existing ones.
   - Add: appends to today's daily note.
   - View: search, then read the note (Capacities API v1 can return full content as Markdown) or open it in the Capacities app.
3. **Notion entry.** Add a new row to a chosen Notion database.

## Platform notes

Neither Android nor iOS lets you type straight into a home-screen widget. The "add note" and "add Notion entry" buttons open a small quick-entry screen in the companion app, then return to the home screen.

| | Android | iOS |
|---|---|---|
| Framework | Jetpack Glance (Kotlin) | WidgetKit + SwiftUI |
| Scrolling list in widget | Yes | No (fixed snapshot of a few items) |
| Buttons in widget | Yes | Yes (iOS 17+, via App Intents) |
| Text input in widget | No, opens quick-entry screen | No, opens app or uses an App Intent prompt |
| Refresh | WorkManager, flexible | System-budgeted timeline, roughly every 15+ min |
| To install on your own phone | Sideload an APK, free | Mac with Xcode; free signing expires every 7 days, $99/yr Apple Developer account to avoid that |

## Layout

```
widgets/
  android/   Android app + Glance widget (not started)
  ios/       iOS app + WidgetKit extension (not started)
```

## Backend

The widget is a client of Noggin backend in `backend/` (see the root README). API keys for Capacities, Notion and Google stay in the backend; the widget only holds the backend URL and `API_TOKEN`. Endpoints it needs: `GET /api/calendar/events?days=1`, `POST /api/capacities/daily-note`, `GET /api/capacities/search`, `POST /api/notion/databases/{label}/rows`, `POST /api/brain/chat` for free-form capture, `GET /api/notifications?unread=true` for bill reminders, and `GET /api/brief/today` for the morning brief. `GET /api/brief/view` returns the whole Today view (agenda, tasks, bills due, daily note and brief) in one call, which may be all the widget needs to show.

## Open questions

- Which Notion database the "add entry" button targets, and which fields it fills.
- Which Google calendars to show.
