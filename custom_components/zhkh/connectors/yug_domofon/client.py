"""HTTP client for the Юг-Домофон billing endpoint."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

import aiohttp
from bs4 import BeautifulSoup
from homeassistant.exceptions import HomeAssistantError

BILLING_URL = "https://xn--c1acyedba1c2e.xn--p1ai/billing.php"
CHECK_PAGE_URL = (
    "https://xn--c1acyedba1c2e.xn--p1ai/"
    "%D1%83%D0%B7%D0%BD%D0%B0%D1%82%D1%8C-%D1%81%D0%B2%D0%BE%D0%B9-%D0%BB%D0%B8%D1%86%D0%B5%D0%B2%D0%BE%D0%B9-%D1%81%D1%87%D0%B5%D1%82/"
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://xn--c1acyedba1c2e.xn--p1ai",
    "Referer": CHECK_PAGE_URL,
}


class YugDomofonConnectionError(HomeAssistantError):
    """Temporary network error while contacting Юг-Домофон."""


class YugDomofonClient:
    """Retrieve a personal account debt using only its account number."""

    def __init__(self, account: str) -> None:
        self._account = account.strip()
        self._session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30),
            headers=_HEADERS,
        )

    @staticmethod
    def _parse_balance(html: str) -> Decimal:
        """Extract balance and convert provider's negative debt to positive debt."""
        soup = BeautifulSoup(html, "html.parser")
        response = soup.select_one(".response-block")
        if response is None:
            raise HomeAssistantError(
                "Юг-Домофон не вернул блок с результатом проверки лицевого счёта"
            )

        text = response.get_text(" ", strip=True)
        match = re.search(
            r"Баланс\s+сч[её]та\s*:\s*([+-]?\s*\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?)",
            text,
            re.IGNORECASE,
        )
        if match is None:
            raise HomeAssistantError(
                "В ответе Юг-Домофона не найдено значение «Баланс счёта»"
            )

        raw = (
            match.group(1)
            .replace("\u00a0", "")
            .replace("\u202f", "")
            .replace(" ", "")
            .replace(",", ".")
        )
        try:
            provider_balance = Decimal(raw)
        except (InvalidOperation, ValueError) as err:
            raise HomeAssistantError(
                "Юг-Домофон вернул некорректное значение баланса"
            ) from err

        # On the provider's page a negative amount represents debt.
        return -provider_balance

    async def async_get_balance(self) -> Decimal:
        """Send a POST containing only lsNumber and return debt in RUB."""
        if not self._account:
            raise HomeAssistantError("Не указан номер лицевого счёта Юг-Домофона")

        try:
            async with self._session.post(
                BILLING_URL,
                data={"lsNumber": self._account},
                allow_redirects=True,
            ) as response:
                if response.status in (408, 429) or response.status >= 500:
                    raise YugDomofonConnectionError(
                        f"Юг-Домофон временно недоступен (HTTP {response.status})"
                    )
                if response.status >= 400:
                    raise HomeAssistantError(
                        f"Юг-Домофон вернул HTTP {response.status}"
                    )
                html = await response.text()
        except (YugDomofonConnectionError, HomeAssistantError):
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise YugDomofonConnectionError(
                f"Ошибка соединения с Юг-Домофоном ({type(err).__name__})"
            ) from err

        return self._parse_balance(html)

    async def async_close(self) -> None:
        """Close the HTTP session."""
        if not self._session.closed:
            await self._session.close()
