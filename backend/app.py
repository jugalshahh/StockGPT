"""
StockGPT Backend Entrypoint for Hugging Face Spaces (Gradio SDK)

This mounts the complete StockGPT FastAPI backend onto Gradio so it runs
seamlessly on Hugging Face's free 16 GB tier with full WebSocket & API support.
"""
import os
import uvicorn
import gradio as gr
from main import app as fastapi_app

# A clean status page shown to visitors who navigate to the Hugging Face Space URL in their browser
with gr.Blocks(title="StockGPT API") as demo:
    gr.Markdown("# 📈 StockGPT Backend API is Online!")
    gr.Markdown(
        """
        Welcome to the **StockGPT Market Engine** running on Hugging Face Spaces.
        
        - **Interactive API Documentation:** [/docs](/docs)
        - **Health Check Endpoint:** [/api/health](/api/health)
        - **Market Indices:** [/api/market/indices](/api/market/indices)
        
        *This space powers the StockGPT trading terminal, live charts, options chain, and AI Copilot.*
        """
    )

# Mount Gradio onto the full FastAPI application
# FastAPI handles all /api/* routes, websockets, and background tasks.
# Gradio provides the frontend landing page on /
app = gr.mount_gradio_app(fastapi_app, demo, path="/")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 7860))
    uvicorn.run(app, host="0.0.0.0", port=port)
