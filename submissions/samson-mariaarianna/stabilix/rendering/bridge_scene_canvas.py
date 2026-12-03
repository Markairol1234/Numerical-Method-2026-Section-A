"""Shared frame setup for the two bridge viewports."""
from vispy.scene import SceneCanvas


class BridgeSceneCanvas(SceneCanvas):
    def _draw_scene(self, bgcolor=None):
        # Translucent overlays disable depth writes. OpenGL also respects
        # that mask when clearing, so restore it before starting each frame.
        self.context.set_depth_mask(True)
        super()._draw_scene(bgcolor)
