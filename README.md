test 12345

This code is in pipeline virtual enviroment , but has been made system wide accessable using echo 'chat() { ~/oracle_chat/venv/bin/python ~/oracle_chat/"$@"; }' >> ~/.bashrc

so to use code from this anywhere useL:

chat your_script.py
chat other_script.py --flag value
