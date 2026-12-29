import os

os.environ["DOTENV_DISABLE"] = "1"  # tests never read a developer's .env

import pytest

from orderslate.llm import LLMClient
from orderslate.pipeline import HistoryProvider, OrderSlate, build_search
from orderslate.trace import NullTracer


@pytest.fixture(scope="session")
def search():
    return build_search(embedder_kind="hashing", dsn="")


@pytest.fixture()
def slate(search):
    return OrderSlate(search, LLMClient("offline", "offline"), HistoryProvider(), NullTracer())
