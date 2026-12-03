Recap video generator #####

source pipeline/bin/activate
pip freeze > requirements.txt
pip install -r requirements.txt

steps:
1. download high quality youtube video [done]
2. transcribe it and chunk it into small clips associated with each senetence
3. generate a new voice over based on the original script and associated with each line/segment
4. make new clip with new voice over
5. merge into new video
