from os import getenv
from typing import Any, Optional

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from app.delivery import Message
from db.nudges import get_setting, set_setting

from agno.utils.log import log_info


def _client() -> WebClient:
    token = getenv("SLACK_TOKEN")
    if not token:
        raise RuntimeError("SLACK_TOKEN is not set")
    return WebClient(token=token)


def _remembered_channel() -> Optional[str]:
    configured = getenv("CENTI_SLACK_CHANNEL", "").strip()
    if configured:
        return configured
    return get_setting("slack_channel")


def resolve_dm_channel(client: Optional[WebClient] = None) -> str:
    saved = _remembered_channel()
    if getenv("CENTI_SLACK_CHANNEL", "").strip():
        return saved or ""
    slack = client or _client()
    response = slack.conversations_list(types="im", limit=100, exclude_archived=True)
    channels: list[dict[str, Any]] = list(response.get("channels") or [])
    humans = [channel for channel in channels if channel.get("is_im") and channel.get("user") != "USLACKBOT"]
    if saved and any(channel.get("id") == saved for channel in humans):
        return saved
    if not humans:
        raise RuntimeError("No Slack direct message with Centi was found")
    humans.sort(key=lambda channel: int(channel.get("updated") or 0), reverse=True)
    channel_id = str(humans[0]["id"])
    set_setting("slack_channel", channel_id)
    return channel_id


class SlackDm:
    """Sends Nudges to the Centi direct message. Attachments need the files:write scope."""

    def send(self, message: Message) -> None:
        client = _client()
        channel = resolve_dm_channel(client)
        try:
            self._post(client, channel, message)
        except SlackApiError as error:
            if error.response.get("error") != "channel_not_found":
                raise
            set_setting("slack_channel", "")
            channel = resolve_dm_channel(client)
            self._post(client, channel, message)
        log_info(f"Posted a Centi Slack message to {channel}")

    def _post(self, client: WebClient, channel: str, message: Message) -> None:
        file = message.attachment
        if file is None:
            client.chat_postMessage(channel=channel, text=message.text)
            return
        client.files_upload_v2(
            channel=channel,
            file=file.data,
            filename=file.name,
            title=file.title,
            initial_comment=message.text,
        )
