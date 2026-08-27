from fastembed import TextEmbedding
from tokenizers import Tokenizer

EMBED_CACHE_DIR = "/root/.cache/huggingface/fastembed"

_model: TextEmbedding | None = None
_tokenizer_cache: dict[str, Tokenizer] = {}


def get_tokenizer(model_name: str) -> Tokenizer:
    if model_name not in _tokenizer_cache:
        _tokenizer_cache[model_name] = Tokenizer.from_pretrained(model_name)
    return _tokenizer_cache[model_name]


def count_tokens(text: str, model_name: str) -> int:
    return len(get_tokenizer(model_name).encode(text).ids)


def get_model(model_name: str, cache_dir: str) -> TextEmbedding:
    global _model
    if _model is None:
        _model = TextEmbedding(model_name=model_name, cache_dir=cache_dir)
    return _model


def embed_texts(texts: list[str], model_name: str, cache_dir: str) -> list[list[float]]:
    model = get_model(model_name, cache_dir)
    return [vec.tolist() for vec in model.embed(texts)]
