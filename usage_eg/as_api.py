from flask import Flask
from llm import generate

app = Flask(__name__)


@app.route("/ask")
def ask():

    response = generate(
        "What is artificial intelligence?"
    )

    return {
        "answer": response
    }
