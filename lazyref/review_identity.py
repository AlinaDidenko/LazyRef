"""Bind a retained assessment to the exact task and image it assessed.

The caller snapshots the context before the model call and verifies session
image files before trusting a matching key. These hashes are identity checks,
not signatures that authenticate an imported session.
"""

import hashlib
import json
import os
from pathlib import Path


_ROOT = Path(__file__).resolve().parent
_RULE_FILES = ("codex.py", "priorities.py", "validation.py",
               "visual_reference.py", "custom_priorities.py")

# Existing photographic reviews keep their rules across transport changes and
# the opt-in museum art prompt. Only these exact LF / CRLF builds are equivalent.
_EQUIVALENT_CODEX_RULES = {
    "36051274e08505aadc227c589a0319d70d2aa62788330b749bde3c41f539fb45":
        "4055333eda6699d7d7e4d34634b0c86054b8cbde3a107036196c6ded2f091147",
    "169154acdebabdc961183653733ccfc329f88521077cce8fdce5578643908d03":
        "d2612abbe667d630d3877101b50665c0336cc88a891a16561f90f8bfa9027747",
    "274e9b23a9f3cfa2d0be387f4efdb482eac56505e98bef1fa1866f18a58be174":
        "4055333eda6699d7d7e4d34634b0c86054b8cbde3a107036196c6ded2f091147",
    "71cadc053c3d0090a75519fed5f0ee1a0aa761ac4a30dfa2ea358406a708e565":
        "d2612abbe667d630d3877101b50665c0336cc88a891a16561f90f8bfa9027747",
}


# Only these exact code revisions retain the same assessment prompt for
# existing requests. Classic custom assessments use a separate condition below.
_UNCHANGED_ASSESSMENTS = {
    "codex.py": {
        # 0.17.1 only changes output language. Saved reviews keep their own text.
        "5dfd2381bd3379da993dfa6b93c6633a7b0ef9a6341d85f795b631e10035741b":
            "274e9b23a9f3cfa2d0be387f4efdb482eac56505e98bef1fa1866f18a58be174",
        "0915693bc4ebfbc974d124518eeed564397b0aaa7e26e3d7d634964618937a8c":
            "71cadc053c3d0090a75519fed5f0ee1a0aa761ac4a30dfa2ea358406a708e565",
        "a355fc8b329d2440f1d64d541b879c395149b7428a1995a30f0d6a14de2e2278":
            "274e9b23a9f3cfa2d0be387f4efdb482eac56505e98bef1fa1866f18a58be174",
        "ac8a15f6754cc0a45bc9929c25808d4e9af90e16a249f0607ed9827bd75bd53a":
            "71cadc053c3d0090a75519fed5f0ee1a0aa761ac4a30dfa2ea358406a708e565",
        "48fa80411a4f675587e13c5d69630b65fe1f517b4e4da9f2b7baa10db02a52c4":
            "274e9b23a9f3cfa2d0be387f4efdb482eac56505e98bef1fa1866f18a58be174",
        "a6e099539fc193ecb66bf66cdb83a1646a34bf6bb6165d63cdf4f1f28cf20931":
            "71cadc053c3d0090a75519fed5f0ee1a0aa761ac4a30dfa2ea358406a708e565",
        "cb798a0dc3b83e13ec4ed48ed1519e795191f2a030dc9b2bcb6fc4689a7aecfd":
            "274e9b23a9f3cfa2d0be387f4efdb482eac56505e98bef1fa1866f18a58be174",
        "99c95096da5630373c884710e5f2f1f991e8f6382c04a632933172e77042bf6b":
            "71cadc053c3d0090a75519fed5f0ee1a0aa761ac4a30dfa2ea358406a708e565",
    },
    "custom_priorities.py": {
        # 0.17.1 only changes output language. Saved reviews keep their own text.
        "7532ad7833833ea515d97f1f5236ad384320c0f7a4916a59a21e13228bc01039":
            "db9524a35c3fc13a3d1b456802f2cb8f9571a6a58cb4995b39fede7385e43e00",
        "1c3a2e5721aae21736642d3931b76486832afdd0fb0e40600d07e332891d2e43":
            "672550a78e7af1291f07c5966a753add3ee4114be6bb8b82d82af67e43a25d09",
        "19c71bb5624bec00e461325766485a5e8d5ca58fa9ea2fb8c4816359ea8fbedd":
            "db9524a35c3fc13a3d1b456802f2cb8f9571a6a58cb4995b39fede7385e43e00",
        "4f1f2e32baf84a69969699e3168fffdb862a03713a28e2810ce5c8f0fbb5efaf":
            "672550a78e7af1291f07c5966a753add3ee4114be6bb8b82d82af67e43a25d09",
        "e083914789cb0070cfc354b1ea310f19b0c38d5598a4300bc9bca98770b045f3":
            "0b68a882163bc840884238fb094c7be59af5fdd52d10780dccac43c055c32b52",
        "6f315e84a9c9e7f1e62452659b27836eb879df54ef813e6af0c276ef4166e485":
            "f811051f78d27c43c0fceecb37b13925cdee69f4f629a29ee9f87678ada7fa3f",
    },
    "priorities.py": {
        # 0.17.1 only changes output language. Saved reviews keep their own text.
        "adc4d9f19022b62ce001c6e03cc9cd2a14055dd2f6636de6935a3bc12177b875":
            "37e2cda4d119f9d29c82239a6a069b349a4d4e6f43cdd167a6d01b24a1019af4",
        "2c35f5eb90aadba31c02d1cf75c208e91dbf4bc5eac46b5f3216a5a5e7ac58db":
            "a9edbb93b859943d3c857691a2965ad6a9b66219bd3fe4b3d2a7d6abb4e80cf2",
    },
    "visual_reference.py": {
        # 0.17.1 only changes output language. Saved reviews keep their own text.
        "b1be8c0d5cc1bd110d4cd15a2b992a21c1ae964757aefc23ed4aa87a8e27404e":
            "d7f09b7f86f0b6d5e2c085201ac75ab33016742e4544364e6bee79c7089032bc",
        "51123e7d4da9d7ee2dec095d19c98252f59c048e7ee50d60649434d8395c3fdb":
            "3cb6aae8478a19feefc4672c3e71b36b7b0b497abf4cd31f6e244c3979dd06ff",
    },
}


def _hash(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _automatic_model_config():
    config = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "config.toml"
    try:
        return {"state": "present", "sha256": _file_digest(config)}
    except FileNotFoundError:
        return {"state": "missing"}
    except OSError as exc:
        # Unknown configuration must never compare equal to an absent one or
        # to an earlier unreadable configuration with different model choices.
        raise OSError("Не вдалося перевірити налаштування автоматичного вибору моделі. "
                      "Повторне використання оцінки зупинено.") from exc


def context_key(request, plan, guide_checksum):
    """Return an exact task identity using the request actually sent to assess.

    ``guide_checksum`` is the verified copied reference's SHA-256, or None.
    Count, storage paths and discovery limits do not alter an image assessment.
    Raw description is deliberately included even when custom priorities build
    a separate effective description; distinct user conditions cannot alias.
    """
    conditions = {
        "description": request.description,
        "search_description": request.search_description,
        "search_profile": request.search_profile,
        "custom_criteria": request.custom_criteria,
        "verify_sources": request.verify_sources,
        "artistic_nudity": request.allows_artistic_nudity,
        "reference_mode": request.reference_mode,
        "model": request.model,
        "reasoning_effort": request.reasoning_effort,
        "enhanced_dedup": request.enhanced_dedup,
        "high_quality_only": request.high_quality_only,
        "criteria": plan.get("criteria", []),
        "guide_sha256": guide_checksum,
    }
    rules = {name: _file_digest(_ROOT / name) for name in _RULE_FILES}
    for name, equivalents in _UNCHANGED_ASSESSMENTS.items():
        rules[name] = equivalents.get(rules[name], rules[name])
    if request.classic_assessment:
        conditions["classic_assessment"] = True
    if request.museum_art:
        conditions["museum_art"] = True
    else:
        rules["codex.py"] = _EQUIVALENT_CODEX_RULES.get(rules["codex.py"], rules["codex.py"])
    return _hash({
        "version": 1,
        "conditions": conditions,
        "rules": rules,
        "automatic_model_config": _automatic_model_config() if not request.model else None,
    })


def row_key(context, row):
    """Bind a task identity to verified image bytes and complete source data."""
    return _hash({
        "context": context,
        "candidate": row["candidate"],
        "sha256": row["sha256"],
        "preview_sha256": row["preview_sha256"],
        "width": row["width"],
        "height": row["height"],
        "method": row["method"],
    })
