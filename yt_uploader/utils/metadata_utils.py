from typing import Dict, List, Optional


def flatten_hashtags(metadata: Optional[Dict]) -> List[str]:
    if not metadata:
        return []
    hashtags = metadata.get("hashtags", {})
    all_tags: List[str] = []
    if isinstance(hashtags, dict):
        for tags in hashtags.values():
            if isinstance(tags, list):
                all_tags.extend([str(tag).strip() for tag in tags if str(tag).strip()])
            elif tags:
                all_tags.append(str(tags).strip())
    return all_tags


def sanitize_youtube_tags(tags: Optional[List[str]], max_total_length: int = 500) -> List[str]:
    if not tags:
        return []

    sanitized: List[str] = []
    seen = set()
    total_length = 0

    for raw_tag in tags:
        normalized = str(raw_tag or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
        pieces = [piece.strip() for piece in normalized.split(",") if piece.strip()]

        for piece in pieces:
            clean = piece.lstrip("#").strip(" ,")
            clean = " ".join(clean.split())
            if not clean:
                continue

            lower_clean = clean.lower()
            if lower_clean in seen:
                continue

            projected_total = total_length + len(clean)
            if sanitized:
                projected_total += 1
            if projected_total > max_total_length:
                return sanitized

            sanitized.append(clean)
            seen.add(lower_clean)
            total_length = projected_total

    return sanitized
