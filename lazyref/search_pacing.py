"""Per-search feedback for Codex image discovery only. No account or host retries."""

import math
import re
from time import monotonic

from .codex import InvalidModelResponse
from .i18n import translate
from .models import check_cancel


# Discovery reports provide a short natural-language limitation, not response
# headers. Never inspect a user query, page title, screening or billing error.
_LIMIT = re.compile(
    r"(?<!\w)(?:http(?:error|/\d(?:\.\d)?)?[\s:_-]*429\b|too many requests\b|"
    r"rate[ _-]?limit(?:ed|ing|s|_exceeded)?\b|"
    r"(?:помилк\w*|ліміт\w*|обмеженн\w*|поверну\w*|отрима\w*|код\w*|"
    r"status|error|returned|received|got)\s*(?:[:(-]\s*)?429\b|"
    r"429(?=[\s:,-]+(?:too many requests|rate[- ]limit)))", re.IGNORECASE)
_NEGATED = re.compile(
    r"(?:\bno(?:\s+more)?|\bwithout|\bnot|\bбез|немає|відсутн\w*|не було|"
    r"не поверну\w*|не отриман\w*|не вдалося відтворити|did not return)"
    r"(?:\s+(?:an?|new|жодн\w*|помил\w*|ознак|повторн\w*))*[\s:()-]*$", re.IGNORECASE)
_SITE = re.compile(r"(?:\b[\w-]+\.(?:com|org|net|ua|io|co|de|fr|jp)\b|https?://|"
                   r"\b(?:host|site|website|source|сайт\w*|домен\w*|джерел\w*)\b)", re.IGNORECASE)
_SEARCH = re.compile(r"\b(?:image search|search service|search quer\w*|запит\w*|пошук\w*)\b", re.IGNORECASE)
_RETRY = re.compile(r"retry[- ]after\b", re.IGNORECASE)


def reported_limit(text):
    """Count a signal once per discovery, even if several queries were affected."""
    if not isinstance(text, str):
        return False
    for part in re.split(r"[;\n]|[.!?]\s+", text[:512]):
        if _SITE.search(part) and not _SEARCH.search(part):
            continue
        if part.strip() == "429":
            return True
        for match in _LIMIT.finditer(part):
            if _NEGATED.search(part[max(0, match.start()-64):match.start()]):
                continue
            if re.match(r"\s+(?:не було|відсутн\w*|немає|not encountered|did not occur)\b",
                        part[match.end():], re.IGNORECASE):
                continue
            return True
    return False


class DiscoveryPacing:
    """Observe responses in launch order. Keep search and photo analysis independent.

    An isolated signal never pauses the next round. Repeated signals in a
    three-round window or a blocked round allow only one web discovery at
    once. Two clean, separately launched rounds restore the normal schedule.
    Never interpret an already in-flight companion as successful recovery.
    """
    WATCH_GAP = 12  # Avoid a speculative burst. Never wait to create a pair.
    DELAYS = (10, 30)

    def __init__(self, metrics, cancel, status, *, clock=monotonic):
        self.metrics, self.cancel, self.status = metrics, cancel, status
        self.clock = clock
        self.last_signal = -10
        self.clean = 0
        self.guarded = False
        self.watch = False
        self.started_guarded = False
        self.explicit_hold = False
        self.batch_signal = False
        self.batch_blocked = False
        self.metrics.update(web_429_partial_rounds=0, web_429_blocked_rounds=0,
                            web_429_guarded_rounds=0, web_429_recoveries=0,
                            web_429_pair_deferrals=0, web_429_state="normal",
                            web_429_wait_seconds=0.0, web_429_work_seconds=0.0)

    def begin(self):
        self.batch_signal = self.batch_blocked = False
        self.started_guarded = self.guarded
        if self.guarded:
            self.metrics["web_429_guarded_rounds"] += 1

    def allow_pair(self, lead):
        """Keep normal work moving, including while a speculative pair is deferred."""
        allowed = not self.guarded and (not self.watch or lead >= self.WATCH_GAP)
        if not allowed:
            self.metrics["web_429_pair_deferrals"] += 1
        return allowed

    def observe(self, number, report, error=None):
        """Mark partial reports separately from a completely unavailable round."""
        blocked = error is not None
        text = str(error) if blocked else report.get("limitation", "")
        if blocked and not isinstance(error, InvalidModelResponse):
            return False
        if not reported_limit(text):
            return False
        if _RETRY.search(text):
            # A server-provided wait is not an invitation to guess a shorter
            # delay. Do not retry this service within this search.
            self.explicit_hold = True
        key = "blocked" if blocked else "partial"
        self.metrics["web_429_" + key + "_rounds"] += 1
        if report is not None:
            report["web_429"] = key
            if blocked:
                report["limitation"] = text[:300]
        repeat = number - self.last_signal <= 2
        self.last_signal = number
        self.batch_signal = True
        self.batch_blocked |= blocked
        self.clean = 0
        self.watch = True
        if blocked or repeat or self.guarded or self.explicit_hold:
            if not self.guarded and not blocked and not self.explicit_hold:
                self.status(translate("Ліміт пошуку повторився. Тимчасово запускаю по одному раунду пошуку."))
            self.guarded = True
            self.metrics["web_429_state"] = "limited"
        else:
            self.metrics["web_429_state"] = "watch"
            self.status(translate("Частина запитів отримала HTTP 429. Зберігаю знахідки й продовжую пошук."))
        return True

    def end(self, successful):
        if self.batch_signal or not successful:
            return
        self.watch = False
        if self.started_guarded:
            self.clean += 1
            if self.clean < 2:
                self.metrics["web_429_state"] = "recovering"
                return
            self.guarded = False
            self.metrics["web_429_recoveries"] += 1
            self.status(translate("Два раунди без обмежень. Повертаю звичайний темп пошуку."))
        self.metrics["web_429_state"] = "normal"

    def pause(self, error, number, total, finished, warnings, work):
        """A blocked attempt uses its own slot. Wait only for *remaining* time.

        The preceding photos can still be in review when a background search
        finishes. This time already counts towards the web-only cooldown.
        """
        used = self.metrics["rate_limit_retries"]
        if (not self.batch_blocked or self.explicit_hold or number >= total
                or used >= len(self.DELAYS)):
            return False
        delay = self.DELAYS[used]
        self.metrics["rate_limit_retries"] += 1
        warnings.append(str(error))
        check_cancel(self.cancel)
        until = finished + delay
        left = min(delay, max(0, math.ceil(until - self.clock())))
        if left:
            self.status(translate("Ліміт пошуку HTTP 429. До наступного вебзапиту до {seconds} с. Відбір може тривати.",
                                  seconds=left))
            if work is not None:
                work()
                check_cancel(self.cancel)
        else:
            self.status(translate("Ліміт пошуку HTTP 429. Час паузи вже минув під час відбору фото."))
        left = min(delay, max(0, math.ceil(until - self.clock())))
        if left:
            self.cancel.wait(left)
            check_cancel(self.cancel)
        self.metrics["web_429_wait_seconds"] += left
        self.metrics["web_429_work_seconds"] += delay-left
        return True
