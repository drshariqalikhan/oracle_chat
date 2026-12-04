Recap video generator #########

source pipeline/bin/activate
pip freeze > requirements.txt
pip install -r requirements.txt

steps:
1. download high quality youtube video [done]
2. transcribe it and chunk it into small clips associated with each senetence

python3 ~/oracle_chat/recap/split_video.py \
  "~/oracle_chat/recap/downloads/THE HUNTING WIVES Season 1 Recap ｜ Must Watch Before Season 2 ｜ Series Explained.mp4" \
  --dir "~/oracle_chat/recap/output"

  
3. generate a new voice over based on the original script and associated with each line/segment
4. make new clip with new voice over
5. merge into new video
