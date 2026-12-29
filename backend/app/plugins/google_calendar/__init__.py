"""Google Calendar as a connector for the Calendar plugin: its calendars show beside Noggin's own on
the Calendar tab, in the Today view and to the brain, and can take new events. Signs in with Google
OAuth; the refresh token is kept in the backend, separate from the phone's account.

The Calendar plugin owns the tab, the routes and the brain's calendar_* tools, and works without this."""

from ...core.plugin import Plugin, SetupGuide, Status
from . import client
from .routes import public
from .settings import settings


def status() -> Status:
    if not settings().client_id:
        return Status("needs_setup", "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")
    if not client.connected():
        return Status("needs_signin", "Sign in with Google", "Sign in", "/auth/google_calendar/start")
    return Status("ready", ", ".join(client.names()))


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Optional: Noggin has its own calendar. Connect Google to see and add to your Google calendars too.",
            "Open [Google Cloud console](https://console.cloud.google.com) and create a project (or pick one).",
            "APIs & Services > Library: enable **Google Calendar API**.",
            "OAuth consent screen: External, testing mode; add your own Google account as a test user.",
            "Credentials > Create credentials > **OAuth client ID** > Web application. Under Authorized redirect URIs, "
            "paste the redirect URI below exactly, with the same http or https, host and port.",
            "Paste the client id and secret below and save.",
            "Press **Sign in** and pick your Google account. Do it in a browser at the address in PUBLIC_BASE_URL.",
        ],
        fields=["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_CALENDAR_IDS"],
        copy={"Authorized redirect URI": client.redirect_uri()},
    )


plugin = Plugin(
    id="google_calendar",
    name="Google Calendar",
    description="Shows your Google calendars beside Noggin's own, and adds, edits and deletes events in them.",
    public_router=public,
    requires=["calendar"],
    brings=["calendar"],
    split_from="calendar",  # it was the Calendar plugin before Noggin had a calendar of its own
    status=status,
    setup=setup_guide,
)
