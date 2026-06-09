# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License.
import json
import os
import requests

subscription_key = os.environ.get("BING_SEARCH_V7_SUBSCRIPTION_KEY", "")
endpoint = "https://api.bing.microsoft.com/v7.0/search"
query = "Insert your query here"

if not subscription_key:
    raise RuntimeError("BING_SEARCH_V7_SUBSCRIPTION_KEY is not set. Add it to .env")

params = {"q": query}
headers = {"Ocp-Apim-Subscription-Key": subscription_key}

try:
    response = requests.get(endpoint, headers=headers, params=params)
    response.raise_for_status()
    print("Headers:")
    print(response.headers)
    print("JSON Response:")
    for i in range(3):
        print("The search results are:")
        print(f"{i}:\n")
        print(response.json()["webPages"]["value"][i]["snippet"])
except Exception as ex:
    raise ex
