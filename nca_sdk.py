import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess


_SOURCE_PATH = Path(__file__).resolve()
DEFAULT_SDK = (_SOURCE_PATH.parents[2] / "work" / "nuc_sdk" / "SDK" / "SDK 2.0"
               if len(_SOURCE_PATH.parents) > 2 else Path("/sdk"))
SDK_ROOT = Path(os.environ.get("NCA_SDK_ROOT", DEFAULT_SDK))
# Public trust certificates live outside the SDK distribution. Container mounts
# must name this directory explicitly rather than deriving it from /sdk parents.
DEFAULT_TRUST_ROOT = SDK_ROOT.parents[1] if len(SDK_ROOT.parents) > 1 else SDK_ROOT.parent
TRUST_ROOT = Path(os.environ.get("NCA_TRUST_ROOT", DEFAULT_TRUST_ROOT))
DEFAULT_JAVA = Path("C:/Program Files/Java/jdk-17/bin/java.exe")
JAVA = Path(os.environ.get("NCA_JAVA", DEFAULT_JAVA))
PROVIDER = SDK_ROOT / "Java" / "provider" / "kalkancrypt-0.7.8-current.jar"
UTILITIES = SDK_ROOT / "Java" / "utils" / "knca_provider_util-0.8.5.jar"
ROOT_CERT = SDK_ROOT / "Keys and Certs" / "CA_Test" / "ROOT" / "root_test_gost_2022.cer"
NCA_CERT = SDK_ROOT / "Keys and Certs" / "CA_Test" / "NCA" / "nca_gost2022_test.cer"
VERIFIER_SOURCE = Path(__file__).with_name("sdk_verify.java")
TEST_TSA_ROOT = TRUST_ROOT / "root_rsa_test_2020.der"
TEST_TSA_CA = TRUST_ROOT / "nca_rsa_test_current.der"
TEST_TSA_ROOT_HASH = "1778a7639bcbf3333e7a83461d1e126bff46a0f74b73d3345356540dad138b11"
TEST_TSA_CA_HASH = "5b92d85a88fdeee7ccdb06771d82fa1faae3de87839edb368ea1ac07fca04f2a"
PRODUCTION_TSA_ROOT = TRUST_ROOT / "tsa_root_gost_2022.der"
PRODUCTION_TSA_CA = TRUST_ROOT / "tsa_nca_gost_2022.der"
PRODUCTION_TSA_ROOT_HASH = "af77725f8328bb24f89d81da3acdf7cee4324248538b7ba2cd2a860517fb9dca"
PRODUCTION_TSA_CA_HASH = "32c7d233a42703a327f3025543a05b930e3f39a786c68dfa196baa86d5618524"
PRODUCTION_RSA_TSA_ROOT = TRUST_ROOT / "production_root_rsa_2020.der"
PRODUCTION_RSA_TSA_CA = TRUST_ROOT / "production_nca_rsa_2022.der"
PRODUCTION_RSA_TSA_ROOT_HASH = "9ba06354b626641715182e4d07c9dbaa1777720fa795d03174ffc68876535dcd"
PRODUCTION_RSA_TSA_CA_HASH = "84fb799a66140950818c056a5d9730acc2a7622cdd4ef0d47113b132fb892905"


def test_sdk_available() -> bool:
    return all(path.is_file() for path in [JAVA, PROVIDER, UTILITIES, ROOT_CERT, NCA_CERT, VERIFIER_SOURCE])


def public_test_chain() -> list[str]:
    if not test_sdk_available():
        return []
    result = []
    for path in (NCA_CERT, ROOT_CERT):
        raw = path.read_bytes()
        if raw.startswith(b"-----BEGIN CERTIFICATE-----"):
            result.append(raw.decode("ascii"))
        else:
            encoded = base64.b64encode(raw).decode("ascii")
            lines = "\n".join(encoded[offset:offset + 64] for offset in range(0, len(encoded), 64))
            result.append(f"-----BEGIN CERTIFICATE-----\n{lines}\n-----END CERTIFICATE-----")
    return result


def verify_test_cms(raw: bytes) -> dict:
    if not test_sdk_available():
        return {"verificationStatus": "sdk_required", "cryptographicallyVerified": False}
    command = [str(JAVA), "--class-path", os.pathsep.join([str(PROVIDER), str(UTILITIES)]), str(VERIFIER_SOURCE), 'test', str(ROOT_CERT), str(NCA_CERT)]
    # NCALayer may obtain a time stamp from the official production TSA even
    # when the signer uses an SDK test certificate. These chains are restricted
    # to timestamp validation and never become accepted signer roots.
    for root, authority, root_hash, authority_hash in (
        (TEST_TSA_ROOT, TEST_TSA_CA, TEST_TSA_ROOT_HASH, TEST_TSA_CA_HASH),
        (PRODUCTION_TSA_ROOT, PRODUCTION_TSA_CA, PRODUCTION_TSA_ROOT_HASH, PRODUCTION_TSA_CA_HASH),
    ):
        if root.is_file() and authority.is_file() and sha256(root.read_bytes()).hexdigest() == root_hash and sha256(authority.read_bytes()).hexdigest() == authority_hash:
            command.extend([str(root), str(authority)])
    try:
        result = subprocess.run(command, input=raw, capture_output=True, timeout=35,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        checks = json.loads(result.stdout.decode("utf-8").strip().splitlines()[-1])
        required = ("cryptographicallyVerified", "certificateChainVerified", "ocspVerified", "timestampVerified")
        if not all(isinstance(checks.get(key), bool) for key in required):
            raise ValueError("Unexpected KalkanCrypt result")
        return {**{key: checks[key] for key in required},
                "verificationStatus": "test_verified" if all(checks[key] for key in required) else "test_incomplete"}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {"verificationStatus": "sdk_error", "cryptographicallyVerified": False,
                "certificateChainVerified": False, "ocspVerified": False, "timestampVerified": False}


def production_sdk_available() -> bool:
    required = (JAVA, PROVIDER, UTILITIES, VERIFIER_SOURCE, PRODUCTION_TSA_ROOT, PRODUCTION_TSA_CA)
    return (all(path.is_file() for path in required)
            and sha256(PRODUCTION_TSA_ROOT.read_bytes()).hexdigest() == PRODUCTION_TSA_ROOT_HASH
            and sha256(PRODUCTION_TSA_CA.read_bytes()).hexdigest() == PRODUCTION_TSA_CA_HASH)


def verify_production_cms(raw: bytes) -> dict:
    required = ("cryptographicallyVerified", "certificateChainVerified", "ocspVerified", "timestampVerified")
    if not production_sdk_available():
        return {"verificationStatus": "sdk_required", **dict.fromkeys(required, False)}
    command = [str(JAVA), "--class-path", os.pathsep.join([str(PROVIDER), str(UTILITIES)]),
               str(VERIFIER_SOURCE), "production", str(PRODUCTION_TSA_ROOT), str(PRODUCTION_TSA_CA)]
    if (PRODUCTION_RSA_TSA_ROOT.is_file() and PRODUCTION_RSA_TSA_CA.is_file()
            and sha256(PRODUCTION_RSA_TSA_ROOT.read_bytes()).hexdigest() == PRODUCTION_RSA_TSA_ROOT_HASH
            and sha256(PRODUCTION_RSA_TSA_CA.read_bytes()).hexdigest() == PRODUCTION_RSA_TSA_CA_HASH):
        command.extend([str(PRODUCTION_RSA_TSA_ROOT), str(PRODUCTION_RSA_TSA_CA)])
    try:
        result = subprocess.run(command, input=raw, capture_output=True, timeout=45,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        checks = json.loads(result.stdout.decode("utf-8").strip().splitlines()[-1])
        if not all(isinstance(checks.get(key), bool) for key in required):
            raise ValueError("Unexpected KalkanCrypt result")
        return {**{key: checks[key] for key in required},
                "verificationStatus": "verified" if all(checks[key] for key in required) else "rejected"}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {"verificationStatus": "sdk_error", **dict.fromkeys(required, False)}
