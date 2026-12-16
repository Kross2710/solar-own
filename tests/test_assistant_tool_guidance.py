"""Regression tests for SOLAR-P3-0007.

_system_for appended _TOOL_GUIDANCE for every provider outside
_OPENAI_PROVIDERS — gemini AND ollama — while only the gemini code path
actually wires tools (_call -> _gemini/_gemini_stream; ollama routes to the
tools-less _ollama, and chat_stream's non-gemini branch passes no tools).
An ollama-configured assistant was therefore told to CALL data-lookup tools
it never receives. Guidance is now gated on the gemini-only tools path.
"""

import unittest

from providers.assistant import (
    _TOOL_GUIDANCE,
    _TOOL_GUIDANCE_EN,
    Assistant,
)


def _system(provider: str, lang: str) -> str:
    cfg = {"provider": provider, "model": "m", "api_key": "***"}
    return Assistant(cfg)._system_for({"live": {}}, lang)


class ToolGuidanceGateTest(unittest.TestCase):
    def test_ollama_vi_omits_tool_guidance(self):
        text = _system("ollama", "vi")
        self.assertNotIn(_TOOL_GUIDANCE, text)
        self.assertNotIn(_TOOL_GUIDANCE_EN, text)

    def test_ollama_en_omits_tool_guidance(self):
        text = _system("ollama", "en")
        self.assertNotIn(_TOOL_GUIDANCE, text)
        self.assertNotIn(_TOOL_GUIDANCE_EN, text)

    def test_gemini_vi_keeps_tool_guidance(self):
        self.assertIn(_TOOL_GUIDANCE, _system("gemini", "vi"))

    def test_gemini_en_keeps_tool_guidance(self):
        self.assertIn(_TOOL_GUIDANCE_EN, _system("gemini", "en"))

    def test_openai_omits_tool_guidance(self):
        text = _system("openai", "vi")
        self.assertNotIn(_TOOL_GUIDANCE, text)
        self.assertNotIn(_TOOL_GUIDANCE_EN, text)

    def test_openrouter_omits_tool_guidance(self):
        text = _system("openrouter", "vi")
        self.assertNotIn(_TOOL_GUIDANCE, text)
        self.assertNotIn(_TOOL_GUIDANCE_EN, text)


if __name__ == "__main__":
    unittest.main()
