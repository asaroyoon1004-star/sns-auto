"""Hook type for scripts that carry none (the 55 old seed scripts), for the analytics tables only.

Generated scripts have one of the 8 types in HOOK_TYPES / HOOK_ARMS. Seed scripts have none, so
hook_style() labels them with its own 4 coarse regex labels, and the report mixes two label sets.
With config decisions.enabled and COPILOT_GITHUB_TOKEN set, a decision model picks one of the 8
types instead; a tie, a probability under decisions.min_probability or any failure keeps the regex
label. The label is never used to pick, write or post a video.
"""
from .scriptgen import hook_style
from . import decide

OPTIONS = {  # ASCII value (decision API rule) -> (Japanese label, description the model reads)
    "statement": ("言い切り", "問いかけずに、やるべきこと・やめるべきことを一文で断言する"),
    "loss": ("損失回避", "知らずに払っている・もらい損ねている金額を示す"),
    "number": ("数字の衝撃", "意外な数字を冒頭に置いて驚かせる"),
    "warning": ("警告", "危険・詐欺・してはいけない行動を警告する"),
    "scene": ("身近な場面", "視聴者の身近な行動や場面から入る"),
    "paradox": ("逆説", "常識と逆のことを言う"),
    "compare": ("比較", "2つ以上のものを比べる"),
    "question": ("疑問", "視聴者に問いかける"),
}
QUESTION = "このショート動画の冒頭の一文（フック）は、どの型に最も当てはまりますか。"


def label_many(hooks, cfg=None, client_runner=None):
    """[(label, source, probability)] per hook. source is "decision" or "regex" (the existing rule)."""
    answers = decide.ask_choices(hooks, QUESTION, {k: d for k, (_, d) in OPTIONS.items()}, cfg, client_runner)
    out = []
    for h, a in zip(hooks, answers):
        if a["value"] in OPTIONS:
            out.append((OPTIONS[a["value"]][0], "decision", a["probability"]))
        else:
            out.append((hook_style(h), "regex", a["probability"]))
    return out


def label(hook, cfg=None):
    return label_many([hook], cfg)[0][0]
