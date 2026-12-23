"""The instagrapi client subclass. Importing this module loads instagrapi, so
import it only where a real client is created."""

from __future__ import annotations

import typer
from instagrapi import Client
from instagrapi.mixins.challenge import ChallengeChoice


class IgClient(Client):
    """Client that prompts for challenge codes on the terminal."""

    def challenge_code_handler(self, username: str, choice: ChallengeChoice) -> str:
        label = "SMS" if choice == ChallengeChoice.SMS else "email"
        return typer.prompt(
            f"Instagram sent a verification code for {username} via {label}. Enter code", err=True
        )
