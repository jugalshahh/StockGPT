"""
StockGPT Backend for Hugging Face Spaces (Gradio + ZeroGPU)
"""
import os
os.environ["GRADIO_SSR_MODE"] = "false"

import uvicorn
import gradio as gr

try:
    import spaces
except ImportError:
    spaces = None

from main import app as fastapi_app

# ZeroGPU requires at least one active function decorated with @spaces.GPU
if spaces:
    @spaces.GPU
    def gpu_market_engine(query: str = "check"):
        return f"ZeroGPU Acceleration Active: {query}"
else:
    def gpu_market_engine(query: str = "check"):
        return f"CPU Engine Active: {query}"

# Gradio interface satisfying ZeroGPU event handler requirement
with gr.Blocks(title="StockGPT Market API") as demo:
    gr.Markdown("# 📈 StockGPT Market Engine is Online!")
    gr.Markdown("Gradio + ZeroGPU enabled for StockGPT.")
    with gr.Row():
        inp = gr.Textbox(label="Engine Query", value="ping")
        btn = gr.Button("Query ZeroGPU")
        out = gr.Textbox(label="Response")
    btn.click(fn=gpu_market_engine, inputs=inp, outputs=out)
    gr.Markdown("- **API Docs:** [/docs](/docs)")
    gr.Markdown("- **Health Check:** [/api/health](/api/health)")

# Mount Gradio onto the full FastAPI app
app = gr.mount_gradio_app(fastapi_app, demo, path="/")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 7860))
    uvicorn.run(app, host="0.0.0.0", port=port)
