# ---
# lambda-test: false  # requires a Minds account, API key and Audience
# ---

# # Rank generated images with a simulated audience using Minds

# You generated a few images, ads or video clips on Modal. Which one will your audience
# prefer, and why?

# This example sends a set of alternatives to [Minds](https://getminds.ai), which shows them to a
# simulated Audience from your own Minds account and returns a ranking per Audience, the winners,
# example reasons, and a link to the saved Study in Minds. It is the step after generation: put
# it at the end of any image or video pipeline and keep the variant your audience prefers.

# The example holds no model and needs no GPU. A small CPU Function forwards the request to a
# public Minds endpoint, which itself runs on Modal, with your own Minds API key.
# Minds usage counts against your Minds plan.

# ## Setup

# You need a Minds account with API access and at least one Audience.
# Create an API key in Minds under Settings, API Keys, and store it as a
# [Modal Secret](https://modal.com/docs/guide/secrets) named `minds-api-key`
# with the key `MINDS_API_KEY`:

# ```bash
# modal secret create minds-api-key MINDS_API_KEY=<your Minds API key>
# ```

# Then run the example with the ID of one of your Audiences:

# ```bash
# modal run 10_integrations/minds_audience_preference.py --audience-id <minds-audience-id>
# ```

import os
import uuid

import modal

app = modal.App("example-minds-audience-preference")

image = modal.Image.debian_slim(python_version="3.12").uv_pip_install(
    "requests==2.32.5"
)

# The public Minds endpoint takes the caller's key in the `X-Minds-Api-Key` header, never in the
# request body. It does not store your key. See the
# [source](https://github.com/minds-ai-co/minds-integrations/tree/main/apps/modal)
# if you would rather deploy the endpoint in your own Modal workspace.

MINDS_PREFERENCE_URL = os.environ.get(
    "MINDS_PREFERENCE_URL",
    "https://getminds--minds-audience-preference-public-publicprefere-300b27.us-east.modal.direct",
)

# By default we compare two sample creatives. In your own pipeline, pass the public URLs of the
# images or videos your generator produced, for example from a
# [Volume](https://modal.com/docs/guide/volumes) served over a web endpoint or an object store.

SAMPLE_ALTERNATIVES = [
    {
        "url": "https://raw.githubusercontent.com/minds-ai-co/minds-integrations/main/apps/comfyui/example_workflows/assets/minds-sample-a.png",
        "label": "Green",
    },
    {
        "url": "https://raw.githubusercontent.com/minds-ai-co/minds-integrations/main/apps/comfyui/example_workflows/assets/minds-sample-b.png",
        "label": "Yellow",
    },
]

# ## Ranking alternatives

# The Function sends 2 to 20 alternatives (public HTTPS image or video URLs, or texts), a
# question and up to 100 Audience IDs. A test usually takes under a minute for images and a few
# minutes for video, so we allow a generous timeout.

# We pass a `request_id`: retrying with the same ID and inputs within 6 hours resumes the same
# test instead of running it twice, so it is safe to retry after a timeout.


@app.function(
    image=image, secrets=[modal.Secret.from_name("minds-api-key")], timeout=1_200
)
def rank_alternatives(
    alternatives: list[dict],
    question: str,
    audience_ids: list[str],
    request_id: str | None = None,
) -> dict:
    import time

    import requests

    payload = {
        "alternatives": alternatives,
        "question": question,
        "audience_ids": audience_ids,
        "request_id": request_id or str(uuid.uuid4()),
    }

    # The endpoint scales to zero when idle, so the first call after a quiet period can get a
    # 503 while a container starts. Retrying with the same `request_id` is always safe.
    for attempt in range(6):
        response = requests.post(
            MINDS_PREFERENCE_URL,
            headers={"X-Minds-Api-Key": os.environ["MINDS_API_KEY"]},
            json=payload,
            timeout=1_100,
        )
        if response.status_code != 503:
            break
        time.sleep(10 * (attempt + 1))

    if not response.ok:
        # Error details name the request ID to retry with; they never contain your key.
        raise RuntimeError(
            f"Minds returned {response.status_code}: {response.text[:500]}"
        )
    return response.json()


# ## Reading the result

# Each Audience keeps its own ranking: `share` is the fraction of simulated respondents who
# picked that alternative, `winners` lists the first place (ties included), and `reasons` holds
# example replies. `reviewUrl` opens the full answers in Minds.

# Results are synthetic and directional: an estimated preference among these alternatives,
# not a prediction of measured ad performance.


@app.local_entrypoint()
def main(
    audience_id: str,
    question: str = "Which creative would make you stop scrolling?",
):
    result = rank_alternatives.remote(SAMPLE_ALTERNATIVES, question, [audience_id])

    for audience in result["audiences"]:
        print(
            f"Audience: {audience['audience']} ({audience['respondents']} respondents)"
        )
        for row in audience["ranking"]:
            print(f"  #{row['rank']} {row['label']}: {row['share']:.0%}")
        for reason in audience["reasons"][:2]:
            print(f"  {reason['choice']}: {reason['text'][:200]}")

    print(f"Full answers: {result['reviewUrl']}")
