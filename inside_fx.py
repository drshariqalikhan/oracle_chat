from llm import generate


def summarize(text):

    return generate(
        f"""
        Summarize:

        {text}
        """
    )


result = summarize(
    "Very long text..."
)

print(result)
