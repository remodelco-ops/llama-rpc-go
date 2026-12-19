"""Copy-and-paste settings for apps that can talk to the address."""


def snippets(base_url: str, api_key: str = "") -> list[dict]:
    """base_url ends in /v1, e.g. http://127.0.0.1:8080/v1"""
    key = api_key or "none"
    return [
        {
            "app": "Any OpenAI-compatible app",
            "note": "Look for a setting called Base URL, API base or OpenAI endpoint.",
            "text": f"Base URL: {base_url}\nAPI key:  {key}\nModel:    (any name works)",
        },
        {
            "app": "Open WebUI",
            "note": "Admin Panel, Settings, Connections, add an OpenAI API connection. "
            "Or start it with these variables.",
            "text": f"OPENAI_API_BASE_URL={base_url}\nOPENAI_API_KEY={key}",
        },
        {
            "app": "Continue (VS Code / JetBrains)",
            "note": "Add under models: in config.yaml.",
            "text": "- name: LlamaLink\n  provider: openai\n  model: llamalink\n"
            f"  apiBase: {base_url}\n  apiKey: {key}",
        },
        {
            "app": "Python (openai package)",
            "note": "",
            "text": "from openai import OpenAI\n"
            f'client = OpenAI(base_url="{base_url}", api_key="{key}")\n'
            'reply = client.chat.completions.create(\n    model="llamalink",\n'
            '    messages=[{"role": "user", "content": "Hello"}],\n)\n'
            "print(reply.choices[0].message.content)",
        },
        {
            "app": "curl",
            "note": "",
            "text": f"curl {base_url}/chat/completions -H \"Content-Type: application/json\" "
            f"-H \"Authorization: Bearer {key}\" "
            "-d \"{\\\"messages\\\":[{\\\"role\\\":\\\"user\\\",\\\"content\\\":\\\"Hello\\\"}]}\"",
        },
    ]
