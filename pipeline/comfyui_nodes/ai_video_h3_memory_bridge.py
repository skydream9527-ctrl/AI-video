"""MiniMax H3 memory hand-off for 24 GB GPUs.

Place between MiniMaxH3ImageToVideo and BasicGuider/SamplerCustomAdvanced.
The conditioning and empty latent have already been produced, so the large text
encoder and VAE can be unloaded before the diffusion model is loaded.
"""

import logging

import comfy.model_management as mm


class AIVideoH3MemoryBridge:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "conditioning": ("CONDITIONING",),
                "latent": ("LATENT",),
            }
        }

    RETURN_TYPES = ("CONDITIONING", "LATENT")
    RETURN_NAMES = ("conditioning", "latent")
    FUNCTION = "execute"
    CATEGORY = "AI Video/MiniMax H3"
    DESCRIPTION = (
        "Release H3 text encoder and VAE after conditioning, before sampling. "
        "Prevents DynamicVRAM from leaving 0 MB available for the diffusion model."
    )

    def execute(self, conditioning, latent):
        logging.info("[AI Video] H3 conditioning ready; unloading models before diffusion sampling")
        mm.unload_all_models()
        mm.soft_empty_cache(True)
        return conditioning, latent


NODE_CLASS_MAPPINGS = {
    "AIVideoH3MemoryBridge": AIVideoH3MemoryBridge,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "AIVideoH3MemoryBridge": "H3 Memory Bridge (release before sampling)",
}
