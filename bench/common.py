import json, re

def extract(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"```(?:json|python)?\s*(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip()

def J(text):
    s = extract(text)
    for cand in (s, s[s.find("{"):s.rfind("}") + 1], s[s.find("["):s.rfind("]") + 1]):
        try:
            return json.loads(cand)
        except Exception:
            pass
    return None

def item(role, level, n, prompt, gold, check):
    return dict(id=f"{role}-L{level}-{n}", role=role, level=level, prompt=prompt, gold=gold, check=check)
