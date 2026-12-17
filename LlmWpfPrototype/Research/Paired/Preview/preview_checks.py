import hashlib,json
def sig(v):
    return hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False, separators=(",", ":")).encode("utf8")).hexdigest()
def require(cond, message):
    if not cond:
        raise ValueError(message)

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
