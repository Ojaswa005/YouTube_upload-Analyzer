from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

from ...features.registry import get_feature_manifests

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
async def home() -> HTMLResponse:
    feature_cards = []
    for feature in get_feature_manifests():
        title = feature["title"]
        description = feature["description"]
        entry_path = feature["entry_path"]
        feature_cards.append(
            (
                "<li>"
                f"<a href='{entry_path}'>{title}</a>"
                f"<p>{description}</p>"
                f"<small><code>{entry_path}</code></small>"
                "</li>"
            )
        )

    content = "".join(feature_cards)
    html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>YouTube Helper Bot</title>
    <style>
      body {{
        margin: 0;
        font-family: "Segoe UI", Tahoma, sans-serif;
        background: linear-gradient(140deg, #f5f9ff, #edf3ff);
        color: #0f172a;
      }}
      .container {{
        width: min(900px, 92vw);
        margin: 28px auto;
      }}
      h1 {{
        margin: 0 0 8px;
        font-size: 32px;
      }}
      p {{
        color: #475569;
      }}
      ul {{
        list-style: none;
        padding: 0;
        margin: 20px 0 0;
        display: grid;
        gap: 14px;
      }}
      li {{
        border: 1px solid #dbe4ee;
        border-radius: 12px;
        background: #ffffff;
        padding: 16px;
      }}
      a {{
        font-size: 20px;
        font-weight: 700;
        color: #1d4ed8;
        text-decoration: none;
      }}
      code {{
        background: #eef4ff;
        border: 1px solid #d3defa;
        border-radius: 999px;
        padding: 3px 10px;
      }}
    </style>
  </head>
  <body>
    <div class="container">
      <h1>YouTube Helper Bot</h1>
      <p>Feature-oriented app shell. Current enabled feature(s):</p>
      <ul>{content}</ul>
    </div>
  </body>
</html>"""
    return HTMLResponse(content=html)


@router.get("/uploader", include_in_schema=False)
async def uploader_shortcut() -> RedirectResponse:
    return RedirectResponse(url="/features/uploader/", status_code=307)


@router.get("/comment-analysis", include_in_schema=False)
async def comment_analysis_shortcut() -> RedirectResponse:
    return RedirectResponse(url="/features/comment-analysis/", status_code=307)
