"""Manual probe: print Stremio's own local API root response.

Not an automated test - requires a live Stremio instance actually
running on this machine. Run by hand while debugging Stremio
detection, same as scripts/potplayer_protocol_probe.py.
"""

import requests

url = "http://127.0.0.1:11470/"

response = requests.get(url)

print(response.text)
