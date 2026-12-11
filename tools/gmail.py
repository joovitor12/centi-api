from os import getenv

from tools.calendar import google_credentials_path, google_dir

from agno.tools.google.gmail import GmailTools

READ_SCOPE = ["https://www.googleapis.com/auth/gmail.readonly"]


def gmail_token_path() -> str:
    return str(google_dir() / "gmail_token.json")


def gmail_connected() -> bool:
    from pathlib import Path

    return Path(gmail_token_path()).is_file()


def build_gmail(interactive: bool = True) -> GmailTools:
    """Agno Gmail toolkit, read-only, using the same Google client as the calendar."""
    gmail = GmailTools(
        credentials_path=google_credentials_path(google_dir()),
        token_path=gmail_token_path(),
        scopes=READ_SCOPE,
        oauth_port=0,
        max_results=12,
        max_body_length=400,
        get_latest_emails=True,
        get_emails_from_user=True,
        get_unread_emails=True,
        get_starred_emails=False,
        get_emails_by_context=True,
        get_emails_by_date=True,
        get_emails_by_thread=False,
        search_emails=True,
        get_message=True,
        mark_email_as_read=False,
        mark_email_as_unread=False,
        star_email=False,
        unstar_email=False,
        archive_email=False,
        create_draft_email=False,
        send_email=False,
        send_email_reply=False,
        list_custom_labels=False,
        apply_label=False,
        remove_label=False,
        delete_custom_label=False,
        get_thread=False,
        search_threads=False,
        get_draft=False,
        list_drafts=False,
        send_draft=False,
        update_draft=False,
        list_labels=False,
        download_attachment=False,
    )
    if (not interactive or getenv("RENDER")) and gmail._auth is not None:
        gmail._auth.interactive = False
    return gmail
