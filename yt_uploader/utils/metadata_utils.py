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


