"""LEIA Digital Studio: local reel generation (M3/M4 MVP).

Pipeline: verified job snapshot -> 3C script (script.py) -> voice per line
(voice.py) -> timed Telugu/English captions (captions.py) -> FFmpeg vertical
composition (compose.py) -> automated quality checks (qc.py).

Entry point: ``python -m studio_render --help`` from the backend directory.
"""
