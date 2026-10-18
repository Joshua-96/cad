"""cadview - local CAD preview: scripts write .tcv files, `python -m cadview` serves them to any number of tabs.

    from cadview import show
    show(part, mock, names=["Halter", "Düse"], colors=[None, "#9aa5b1"], alphas=[1, 0.5])
    # -> projects/<project>/exports/<script>.tcv, viewer: http://127.0.0.1:8765/?model=<project>/<script>

Server:      python -m cadview [--port 8765]
Screenshots: python -m cadview.shot <project>/<part> [--view iso] [--out file.png]
"""
from .api import PORT, show, show_mesh, smooth_normals, viewer_url

__all__ = ["PORT", "show", "show_mesh", "smooth_normals", "viewer_url"]
