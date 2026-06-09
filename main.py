import json
import re
import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError
from openai import OpenAI

from models import ProjectDraft
from linear_client import LinearClient

app = FastAPI(title="AI Project Manager")

JSON_SCHEMA = """
{
  "name": "string - Project name",
  "description": "string - Detailed project description",
  "milestones": [
    {
      "name": "string - Milestone name",
      "target_date": "string or null - Target date in YYYY-MM-DD format",
      "issues": [
        {
          "title": "string - Issue title",
          "description": "string - Issue description",
          "priority": "integer 0-4 - 0=No priority, 1=Urgent, 2=High, 3=Medium, 4=Low"
        }
      ]
    }
  ]
}
"""

SYSTEM_PROMPT = """You are an AI Project Manager. Analyze the user's requirements and generate a detailed, well-structured project plan.

CRITICAL: Your entire response MUST be a single valid JSON object. Do NOT wrap it in markdown code fences (no ```json). Do NOT add any text before or after the JSON. Just output the raw JSON object.

The JSON must conform exactly to this schema:

{schema}

Rules:
- Create 2-5 milestones that group logically related work.
- Each milestone should have 2-6 specific, actionable issues.
- target_date must be in YYYY-MM-DD format or null.
- Priority: 0=No priority, 1=Urgent, 2=High, 3=Medium, 4=Low.
- Project description: keep it under 250 characters, one concise paragraph.
- Issue descriptions: keep each under 1500 characters, be specific and actionable.

REMEMBER: Output ONLY the JSON object. Start with {{ and end with }}. No other text."""


class GenerateRequest(BaseModel):
    file_content: str
    extra_instructions: str = ""
    model: str
    api_key: str


class ItemsCreated(BaseModel):
    project_name: str = ""
    project_url: str = ""
    milestones: int = 0
    issues: int = 0


def extract_json(text: str) -> str:
    """Try to extract a JSON object from text that may contain markdown."""
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        return match.group(1).strip()

    match = re.search(r"(\{[\s\S]*\})", text)
    if match:
        return match.group(1).strip()

    return text.strip()


@app.get("/")
async def serve_frontend():
    return FileResponse("static/index.html")


@app.post("/api/generate-project")
async def generate_project(req: GenerateRequest):
    if not req.api_key.strip():
        raise HTTPException(status_code=400, detail="OpenRouter API Key is required.")

    if not req.file_content.strip():
        raise HTTPException(status_code=400, detail="File content is required.")

    try:
        client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=req.api_key)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to initialize OpenRouter client: {str(e)}")

    user_prompt = f"Requirements:\n{req.file_content}"
    if req.extra_instructions.strip():
        user_prompt += f"\n\nAdditional Instructions:\n{req.extra_instructions}"

    try:
        response = client.chat.completions.create(
            extra_headers={
                "HTTP-Referer": "http://localhost:8000",
                "X-Title": "AI Project Manager",
            },
            model=req.model,
            messages=[
                {
                    "role": "system",
                    "content": SYSTEM_PROMPT.format(schema=JSON_SCHEMA),
                },
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,
        )
    except Exception as e:
        err = str(e)
        if "401" in err or "unauthorized" in err.lower() or "invalid api key" in err.lower():
            raise HTTPException(status_code=401, detail="Invalid OpenRouter API Key.")
        if "402" in err or "insufficient" in err.lower() or "credits" in err.lower():
            raise HTTPException(status_code=402, detail="OpenRouter account has insufficient credits.")
        raise HTTPException(status_code=502, detail=f"OpenRouter API error: {err[:500]}")

    raw_content = response.choices[0].message.content
    if not raw_content:
        raise HTTPException(status_code=502, detail="OpenRouter returned an empty response.")

    cleaned = extract_json(raw_content)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=422,
            detail=f"The AI returned invalid JSON that could not be parsed. Raw response excerpt: {raw_content[:500]}",
        )

    try:
        project_draft = ProjectDraft(**parsed)
    except ValidationError as ve:
        error_fields = []
        for err in ve.errors():
            loc = " -> ".join(str(l) for l in err["loc"])
            error_fields.append(f"{loc}: {err['msg']}")
        raise HTTPException(
            status_code=422,
            detail=f"The AI's JSON does not match the expected schema. Errors: {'; '.join(error_fields[:10])}",
        )

    try:
        lc = LinearClient()
    except ValueError as e:
        raise HTTPException(status_code=500, detail=str(e))

    try:
        result = lc.create_full_project(project_draft)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Linear API error: {str(e)}")

    return JSONResponse(
        content={
            "success": True,
            "message": "Project created successfully in Linear.",
            "project_url": result["project"].get("url", ""),
            "milestones_created": len(result["milestones"]),
            "issues_created": len(result["issues"]),
        }
    )


@app.get("/api/models")
async def list_models(api_key: str = Query(..., description="OpenRouter API key")):
    if not api_key.strip():
        raise HTTPException(status_code=400, detail="API key is required.")

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                "https://openrouter.ai/api/v1/models",
                headers={"Authorization": f"Bearer {api_key.strip()}"},
            )
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Request to OpenRouter timed out.")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch models: {str(e)}")

    if resp.status_code == 401:
        raise HTTPException(status_code=401, detail="Invalid OpenRouter API Key.")
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"OpenRouter returned status {resp.status_code}")

    data = resp.json()
    models = []

    for m in data.get("data", []):
        model_id = m.get("id", "")
        model_name = m.get("name", model_id)
        context_length = m.get("context_length", 0)
        pricing = m.get("pricing", {})
        prompt_cost = float(pricing.get("prompt", 0)) * 1_000_000 if pricing else 0
        completion_cost = float(pricing.get("completion", 0)) * 1_000_000 if pricing else 0

        models.append({
            "id": model_id,
            "name": model_name,
            "context_length": context_length,
            "prompt_cost_per_1m": round(prompt_cost, 4),
            "completion_cost_per_1m": round(completion_cost, 4),
        })

    sorted_models = sorted(models, key=lambda m: m["name"].lower())
    return {"models": sorted_models}


@app.get("/api/linear/teams")
async def list_teams():
    try:
        lc = LinearClient()
    except ValueError as e:
        raise HTTPException(status_code=500, detail=str(e))

    query = """
    query {
        teams {
            nodes {
                id
                name
                key
            }
        }
    }
    """
    result = lc._execute(query)
    teams = [
        {"id": t["id"], "name": t["name"], "key": t["key"]}
        for t in result.get("teams", {}).get("nodes", [])
    ]
    return {"teams": teams}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)