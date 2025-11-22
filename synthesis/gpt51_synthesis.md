1. GLOBAL OVERVIEW
-------------------

The component is a command-line tool with two primary modes: signing and verifying container files (here, APKs). The top-level entry (`com.android.apksigner.ApkSignerTool.main`) parses command-line arguments, selects a subcommand (`sign`, `verify`, plus others not shown in the graph), and then hands control to more specialized routines. Those subcommands in turn build configuration objects, assemble cryptographic material (keys, certificates, lineages), and drive lower-level engines that operate directly on the container’s ZIP-like structure.

On the signing side, the flow starts in `ApkSignerTool.sign`, which parses options (input/output, which schemes to use, key sources, SDK constraints, providers) and creates one or more signer configurations via `ApkSignerTool.getSignerConfig`. Signer configuration is built around `SignerParams`, which can pull private keys and certificate chains either from a keystore or from raw files. That subsystem has two major strategies (`loadPrivateKeyAndCertsFromKeyStore` vs `loadPrivateKeyAndCertsFromFiles`), each delegating to helpers for keystore I/O, password handling, decryption of PKCS#8 keys, and certificate parsing. Once configured, `com.android.apksig.ApkSigner` orchestrates the actual mutation of the archive: it opens input/output as abstract data sources/sinks, parses ZIP sections, and invokes a signing engine to generate V1-style JAR entries, V2/V3 signing blocks, an optional source-stamp block, and any required padding, then writes out the final structure.

On the verification side, `ApkSignerTool.verify` parses verification options (SDK ranges, verbosity, which schemes to check, whether to verify a source stamp, etc.) and constructs an `ApkVerifier`. `ApkVerifier.verify` prepares an input data source, then delegates to a richer `verify(DataSource)` method that coordinates scheme-specific verifiers: V1 (not fully shown), V2, V3, V4, and a separate source-stamp verifier. Scheme-specific verifiers slice the archive into “before signing block / signing block / central directory / EOCD” regions, use shared utilities to locate the appropriate signature blocks, parse signer structures, compute and compare content digests, and enforce constraints such as SDK version coverage and cross-scheme consistency. Results and issues are accumulated into structured result objects rather than relying solely on exceptions.

A notable cross-cutting subsystem is the APK signing block utility layer (`ApkSigningBlockUtils` and `ApkSigningBlockUtilsLite`, plus ZIP helpers). These functions encapsulate structural parsing of the container, discovery and extraction of signature blocks by ID, digest computation over specific byte ranges, and low-level EOCD manipulation. They are used both during signing (to construct the final signing block) and verification (to locate and validate existing blocks). Another shared subsystem handles “source stamp” data: during signing (`V2SourceStampSigner.generateSourceStampBlock`) the tool collects scheme digests and emits a dedicated block; during verification (`V2SourceStampVerifier.verify` and `SourceStampVerifier.verifyV2SourceStamp`) it validates certificate digests and signatures over those digests.

Across the codebase there is a repeated pattern of: (1) configuration/argument parsing, (2) loading/decoding structured inputs (keystores, keys, certs, signature blocks), (3) building internal representations (signer configs, manifest structures, digest maps, signature scheme blocks), (4) performing cryptographic or structural verification, and finally (5) emitting either new structures (signed entries/blocks) or result summaries. Modular boundaries roughly follow these responsibilities: CLI and high-level configuration (`ApkSignerTool`, `ApkSigner`, `ApkVerifier`), key & certificate loading (`SignerParams` and password utilities), ZIP/signing-block manipulation (`ApkSigningBlockUtils*`, `ZipSections/ZipUtils`), scheme-specific signers/verifiers (V1, V2, V3, V4, source-stamp), and result/reporting utilities.


2. MAIN FLOWS
-------------

### Flow: com.android.apksigner.ApkSignerTool.main args_count=1

1. `com.android.apksigner.ApkSignerTool.main args_count=1`  
   → Parses command-line arguments, handles `--help`/`--version`, and dispatches to subcommands.
2. `com.android.apksigner.ApkSignerTool.sign args_count=1`  
   → Executed when the `sign` subcommand is selected; enters signing pipeline.
3. `com.android.apksigner.ApkSignerTool.verify args_count=1`  
   → Executed when the `verify` subcommand is selected; enters verification pipeline.  
   (Other subcommands like `rotate`/`lineage` exist but are not connected in this graph.)

---

### Flow: com.android.apksigner.ApkSignerTool.sign args_count=1  (Signing pipeline)

1. `com.android.apksigner.ApkSignerTool.sign args_count=1`  
   → Parses signing options, sets up per-signer `SignerParams`, provider specs, and global flags (which schemes, SDK bounds, output paths).
2. `com.android.apksigner.ApkSignerTool.getSignerConfig args_count=3`  
   → For each logical signer, loads key/certs and builds an `ApkSigner.SignerConfig`, including v1 signature basename and optional lineage binding.
3. `com.android.apksigner.SignerParams.loadPrivateKeyAndCerts args_count=1`  
   → Validates that exactly one of keystore vs key/cert files is configured, routes to appropriate loading method.
4. (Keystore path) `com.android.apksigner.SignerParams.loadPrivateKeyAndCertsFromKeyStore args_count=1`  
   → Initializes a KeyStore instance, gets keystore/key passwords, loads keystore contents, resolves key alias, and extracts private key + certificate chain.  
   4.1. `com.android.apksigner.SignerParams.loadKeyStoreFromFile args_count=3`  
        → Attempts to load the KeyStore from a file for each candidate password.  
   4.2. `com.android.apksigner.SignerParams.getKeyStoreKey args_count=3`  
        → Attempts to retrieve the private key entry using candidate passwords.
5. (File path) `com.android.apksigner.SignerParams.loadPrivateKeyAndCertsFromFiles args_count=1`  
   → Validates that key and cert files are set, reads/decrypts PKCS#8 key, parses certificate(s).  
   5.1. `com.android.apksigner.SignerParams.decryptPkcs8EncodedKey args_count=2`  
        → Tries multiple passwords to decrypt an encrypted PKCS#8 key, returning a key spec.  
   5.2. `com.android.apksigner.SignerParams.loadPkcs8EncodedPrivateKey args_count=1`  
        → Tries RSA/EC/DSA factories to build a `PrivateKey` from the key spec.
6. `com.android.apksig.ApkSigner.sign args_count=0`  
   → Prepares input/output from files or preconfigured data sources, wraps them as abstract `DataSource`/`DataSink`, then delegates to the 3-arg signer.
7. `com.android.apksig.ApkSigner.sign args_count=3`  
   → Core signer: parses the input container (ZIP sections, existing signing block), initializes a signing engine with signer configs and flags, and orchestrates entry processing and signature generation.  
   7.1. `com.android.apksig.ApkSignerEngine.outputJarEntries args_count=0`  
        → Drives V1-style signing: collects digests, (re)generates manifest, and produces signature-related JAR entries.  
        7.1.1. `com.android.apksig.internal.apk.v1.V1SchemeSigner.sign args_count=6`  
               → Validates signer count, generates a manifest from digests, and signs it.  
               7.1.1.1. `com.android.apksig.internal.apk.v1.V1SchemeSigner.signManifest args_count=5`  
                        → Produces .SF + signature block entries for each signer and assembles final JAR entries.  
   7.2. `com.android.apksig.ApkSignerEngine.outputZipSections2 args_count=3`  
        → Thin wrapper that invokes the engine’s internal ZIP-section output logic with a fixed flag.  
        7.2.1. `com.android.apksig.DefaultApkSignerEngine.outputZipSectionsInternal args_count=4`  
               → Coordinates V2/V3/source-stamp signing and construction of the overall APK signing block, padding, and EOCD adjustments.  
               7.2.1.1. `com.android.apksig.internal.apk.v2.V2SchemeSigner.generateApkSignatureSchemeV2Block args_count=7`  
                        → Computes content digests and builds the V2 scheme block from signer configs and APK sections.  
               7.2.1.2. `com.android.apksig.internal.apk.v3.V3SchemeSigner.generateApkSignatureSchemeV3BlockAndDigests args_count=0`  
                        → Computes content digests and generates the V3 scheme block, bundling both into a result object.  
               7.2.1.3. `com.android.apksig.internal.apk.stamp.V2SourceStampSigner.generateSourceStampBlock args_count=0`  
                        → Assembles the source stamp block from a signer config and per-scheme digests.  

(Additional lower-level calls like manifest generation, padding, digest computation, and final block assembly occur inside these nodes but are not further expanded here.)

---

### Flow: com.android.apksigner.ApkSignerTool.verify args_count=1  (Standard verification)

1. `com.android.apksigner.ApkSignerTool.verify args_count=1`  
   → Parses verification options (APK input, SDK min/max, verbosity, certificate printing, optional v4 file, source-stamp options). Routes between regular APK verification and dedicated source-stamp-only verification.
2. Standard APK verification branch (default):  
   2.1. `com.android.apksig.ApkVerifier.verify args_count=0`  
        → Chooses between existing `DataSource` or file-backed APK; wraps as `DataSource`; delegates to core verifier.  
   2.2. `com.android.apksig.ApkVerifier.verify args_count=1`  
        → Central verifier: given an APK data source and options, runs V1–V4 scheme checks as applicable, compares cross-scheme results, enforces target-SDK vs scheme requirements, and records results.  
        2.2.1. `com.android.apksig.internal.apk.v2.V2SchemeVerifier.verify args_count=7`  
               → Extracts signing block and ZIP slices and forwards to a deeper v2 verifier.  
               2.2.1.1. `com.android.apksig.internal.apk.ApkSigningBlockUtils.findSignature args_count=4`  
                        → Locates the scheme’s signing block within the APK signing block using a block ID.  
               2.2.1.2. `com.android.apksig.internal.apk.v2.V2SchemeVerifier.verify args_count=10`  
                        → Parses signers, collects the content digest algorithms to verify, and calls integrity verification.  
                        2.2.1.2.1. `com.android.apksig.internal.apk.v2.V2SchemeVerifier.parseSigners args_count=7`  
                                   → Parses and structurally validates v2 signers into a result object.  
                        2.2.1.2.2. `com.android.apksig.internal.apk.ApkSigningBlockUtils.verifyIntegrity args_count=6`  
                                   → Computes actual content digests over APK sections, compares with expected digests, and enforces alignment constraints for certain digest types.  
        2.2.2. `com.android.apksig.internal.apk.v3.V3SchemeVerifier.verify args_count=0`  
               → For v3 signatures: finds the v3 block, slices APK sections, parses signers, verifies integrity and SDK coverage, and consolidates signing certificate lineages.  
               (Internally also calls `ApkSigningBlockUtils.findSignature` and `verifyIntegrity` similarly to v2.)
        2.2.3. (Not fully shown) V1/V4 and source-stamp checks are also incorporated, with their own verifiers.  

3. Result reporting and optional certificate output occur back in `ApkSignerTool.verify` after `ApkVerifier.verify` returns.

---

### Flow: com.android.apksigner.ApkSignerTool.verify args_count=1  (Source-stamp-focused verification branch)

When `--verify-source-stamp` is specified, `ApkSignerTool.verify` additionally or exclusively invokes a dedicated source-stamp path:

1. `com.android.apksig.ApkVerifier.verifySourceStamp args_count=1`  
   → Prepares the APK data source (file or preconfigured `DataSource`), handles IO exceptions, and delegates to the core source-stamp verifier.
2. `com.android.apksig.ApkVerifier.verifySourceStamp args_count=2`  
   → Looks for the `stamp-cert-sha256` entry in the central directory; if present, validates it against an expected digest (if supplied). If valid, it gathers per-scheme APK content digests and verifies a source-stamp block if present.  
   2.1. `com.android.apksig.ApkVerifier.getApkContentDigests args_count=7`  
        → Thin wrapper that forwards parameters plus a max-SDK value to the main implementation.  
   2.2. `com.android.apksig.ApkVerifier.getApkContentDigests args_count=8`  
        → For a given scheme version (2, 3, or 31), finds the corresponding signature block, parses its signers, and extracts content digests into a map keyed by digest algorithm.  
        - Uses `ApkSigningBlockUtils.findSignature` and either `V2SchemeVerifier.parseSigners` or `V3SchemeVerifier.parseSigners` depending on scheme version.
   2.3. `com.android.apksig.internal.apk.stamp.V2SourceStampVerifier.verify args_count=6`  
        → Given a source-stamp block, source-stamp certificate digest, and a map of per-scheme APK digests, runs `SourceStampVerifier.verifyV2SourceStamp` and sets overall verification status based on accumulated errors/warnings.  
        2.3.1. `com.android.apksig.internal.apk.stamp.SourceStampVerifier.verifyV2SourceStamp args_count=7`  
               → Verifies the source-stamp certificate, validates signatures over per-scheme digests, and optionally parses additional stamp attributes.  
               - `SourceStampVerifier.verifySourceStampCertificate args_count=4` checks that the encoded certificate matches the expected SHA-256 digest.  
               - `SourceStampVerifier.verifySourceStampSignature args_count=6` parses signature records, selects appropriate ones by algorithm/SDK range, and uses the certificate’s public key to verify signatures over supplied data.


3. CORE vs SUPPORT CODE
------------------------

(Only functions present in the artifacts are listed.)

### Core logic

These functions orchestrate primary behaviors, enforce key rules, or perform the essential signing/verification transformations.

- `com.android.apksigner.ApkSignerTool.sign args_count=1`  
  — Top-level signing controller: interprets user options and decides which schemes, keys, and outputs are used.

- `com.android.apksigner.ApkSignerTool.verify args_count=1`  
  — Top-level verification controller: interprets verification options, determines which checks to run and how results are reported.

- `com.android.apksigner.ApkSignerTool.getSignerConfig args_count=3`  
  — Assembles signer configuration from loaded key material, including v1 basename and lineage rules.

- `com.android.apksigner.SignerParams.loadPrivateKeyAndCerts args_count=1`  
  — Enforces mutual exclusivity of keystore vs file-based credentials and routes to the chosen loading strategy.

- `com.android.apksigner.SignerParams.loadPrivateKeyAndCertsFromKeyStore args_count=1`  
  — Implements the main policy for extracting private keys and cert chains from keystores (type/provider/alias logic).

- `com.android.apksigner.SignerParams.loadPrivateKeyAndCertsFromFiles args_count=1`  
  — Main policy for file-based key/cert loading, including decryption and certificate-chain building.

- `com.android.apksigner.SignerParams.decryptPkcs8EncodedKey args_count=2`  
  — Core decryption loop for encrypted PKCS#8 keys, selecting a working password.

- `com.android.apksigner.SignerParams.loadPkcs8EncodedPrivateKey args_count=1`  
  — Core algorithm-selection logic for interpreting PKCS#8 key specs (RSA/EC/DSA resolution).

- `com.android.apksig.ApkSigner.sign args_count=3`  
  — Central signing pipeline: parses input structure, drives the signer engine, manages entry processing, signing blocks, and optional features (pinning, source stamp, V4).

- `com.android.apksig.ApkSignerEngine.outputJarEntries args_count=0`  
  — High-level V1-signing orchestration: collects digests, constructs or reuses manifests, and determines which JAR entries must be emitted/updated.

- `com.android.apksig.DefaultApkSignerEngine.outputZipSectionsInternal args_count=4`  
  — High-level orchestration for building V2/V3/source-stamp blocks and combining them into the final APK signing block with padding and digest metadata.

- `com.android.apksig.internal.apk.v1.V1SchemeSigner.sign args_count=6`  
  — V1 scheme coordinator: validates signer count, generates manifest from digests, and delegates manifest signing.

- `com.android.apksig.internal.apk.v1.V1SchemeSigner.signManifest args_count=5`  
  — V1 manifest signing: creates signature files/blocks per signer and assembles the resulting signature entries.

- `com.android.apksig.internal.apk.v2.V2SchemeSigner.generateApkSignatureSchemeV2Block args_count=7`  
  — V2 scheme orchestrator: computes scheme-specific content digests and uses them to build the V2 signing block.

- `com.android.apksig.internal.apk.v2.V2SchemeSigner.generateApkSignatureSchemeV2Block args_count=4`  
  — Inner V2 block builder taking computed digests and signer configs and producing the final scheme block.

- `com.android.apksig.internal.apk.ApkSigningBlockUtils.computeContentDigests args_count=5`  
  — Core digest computation over structural segments; used by multiple schemes and by integrity verification.

- `com.android.apksig.internal.apk.v3.V3SchemeSigner.generateApkSignatureSchemeV3BlockAndDigests args_count=0`  
  — V3 scheme orchestrator: triggers digest computation and constructs a combined block+digest bundle.

- `com.android.apksig.internal.apk.v3.V3SchemeSigner.generateApkSignatureSchemeV3Block args_count=1`  
  — Inner V3 block builder, creating the structured v3 signing data from previously computed digests.

- `com.android.apksig.internal.apk.stamp.V2SourceStampSigner.generateSourceStampBlock args_count=0`  
  — Assembles the source-stamp block from configured certificates, per-scheme digests, and attributes.

- `com.android.apksig.internal.apk.stamp.V2SourceStampSigner.getSignedDigestsFor args_count=4`  
  — Selects and prepares the digests that will be covered by the source-stamp signatures.

- `com.android.apksig.internal.apk.ApkSigningBlockUtils.generateSignaturesOverData args_count=2`  
  — Cryptographically signs arbitrary data (here, stamp attributes) with a signer config.

- `com.android.apksig.ApkVerifier.verify args_count=1`  
  — Central verification pipeline: chooses which schemes to check based on SDK constraints and inputs, coordinates per-scheme verifiers, and enforces cross-scheme and target-SDK rules.

- `com.android.apksig.internal.apk.v2.V2SchemeVerifier.verify args_count=10`  
  — V2 verification coordinator: drives signer parsing and integrity verification, then sets verification result status.

- `com.android.apksig.internal.apk.v2.V2SchemeVerifier.parseSigners args_count=7`  
  — Detailed v2 signer parsing and validation (structure, count, individual signer fields) with error aggregation.

- `com.android.apksig.internal.apk.ApkSigningBlockUtils.verifyIntegrity args_count=6`  
  — Integrity check core: computes digests over APK sections, compares them with expected digests, enforces layout/alignment assumptions, and mutates EOCD for digest computation.

- `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.findSignature args_count=3`  
  — Full retrieval of the APK signing block and extraction of the requested signature scheme block plus structural offsets.

- `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.findApkSignatureSchemeBlock args_count=2`  
  — Locates a specific signature scheme sub-block within the main signing block by ID.

- `com.android.apksig.apk.ApkUtilsLite.findApkSigningBlock args_count=2`  
  — Low-level discovery of the main APK signing block in the container structure.

- `com.android.apksig.internal.apk.v3.V3SchemeVerifier.verify args_count=0`  
  — V3 verification coordinator: finds the v3 block, parses signers, verifies integrity, checks SDK-range continuity, and consolidates lineages.

- `com.android.apksig.ApkVerifier.verifySourceStamp args_count=2`  
  — Source-stamp verification controller: locates stamp certificate digest entry, validates it, triggers digest collection, and invokes the stamp verifier.

- `com.android.apksig.internal.apk.stamp.V2SourceStampVerifier.verify args_count=6`  
  — Overall V2 source-stamp verification wrapper: drives `verifyV2SourceStamp` and determines final verified status.

- `com.android.apksig.internal.apk.stamp.SourceStampVerifier.verifyV2SourceStamp args_count=7`  
  — Core logic to verify the source-stamp block: certificate integrity, signatures over per-scheme APK digests, and optional attribute parsing.

- `com.android.apksig.internal.apk.stamp.SourceStampVerifier.verifySourceStampSignature args_count=6`  
  — Cryptographic verification of stamp signatures: parses signature records, selects appropriate algorithms, and performs signature checks.

- `com.android.apksig.ApkVerifier.getApkContentDigests args_count=8`  
  — Extracts scheme-specific content digests by locating the appropriate signature block and parsing per-signer digest metadata.

- `com.android.apksig.internal.apk.v3.V3SchemeVerifier.parseSigners args_count=0`  
  — Core v3 signer parsing and validation, populating result structures and digest requirements.

### Supporting / helper / routing code

These are routers, wrappers, input/output handlers, data-structure parsers, or narrowly scoped helpers.

- `com.android.apksigner.ApkSignerTool.main args_count=1`  
  — CLI entrypoint and dispatcher for subcommands.

- `com.android.apksigner.SignerParams.loadKeyStoreFromFile args_count=3`  
  — Keystore loading helper that iterates passwords and manages `FileInputStream` lifecycle.

- `com.android.apksigner.SignerParams.getKeyStoreKey args_count=3`  
  — Helper for iterating candidate passwords to retrieve a key from a keystore.

- `com.android.apksig.ApkSigner.sign args_count=0`  
  — I/O wrapper around the 3-arg signer, providing file-based vs preexisting data source paths and cleanup.

- `com.android.apksig.ApkSignerEngine.outputZipSections2 args_count=3`  
  — Thin wrapper adding a constant flag and delegating to `outputZipSectionsInternal`.

- `com.android.apksig.internal.apk.v1.V1SchemeSigner.generateSignatureBlock args_count=2`  
  — Block-construction helper for v1 signatures (still significant, but structurally a callee of `signManifest`).

- `com.android.apksig.internal.apk.v1.V1SchemeSigner.generateSignatureFile args_count=4`  
  — Helper for constructing the v1 `.SF` content from digests and manifest data.

- `com.android.apksig.ApkVerifier.verify args_count=0`  
  — I/O wrapper that picks between file vs pre-supplied `DataSource` and forwards to the core verifier.

- `com.android.apksig.internal.apk.v2.V2SchemeVerifier.verify args_count=7`  
  — Structural wrapper for slicing APK data and dispatching to the 10-arg core verifier.

- `com.android.apksig.internal.apk.ApkSigningBlockUtils.findSignature args_count=4`  
  — Delegates to the `Lite` variant and rewraps exceptions; primarily error-mapping boilerplate.

- `com.android.apksig.ApkVerifier.verifySourceStamp args_count=1`  
  — I/O wrapper for source-stamp verification, dealing with RandomAccessFile lifecycle and top-level error mapping.

- `com.android.apksig.internal.apk.stamp.SourceStampVerifier.verifySourceStampCertificate args_count=4`  
  — Helper to read, parse, and digest-validate a certificate from a buffer, recording warnings as needed.

- `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.readLengthPrefixedByteArray args_count=1`  
  — Generic reader for a length-prefixed byte array from a buffer.

- `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.getSignaturesToVerify args_count=4`  
  — Helper to filter parsed signatures to those relevant for a given SDK range.

- `com.android.apksig.ApkVerifier.getApkContentDigests args_count=7`  
  — Simple delegator that adds a max-SDK parameter and calls the 8-arg version.

- `com.android.apksig.internal.apk.v3.V3SchemeVerifier.parseSigners args_count=3`  
  — Configuration/builder wrapper that feeds inputs into the 0-arg parseSigners implementation.

- All `PasswordRetriever.getPasswords`, `DataSources.asDataSource`, `DataSinks.asDataSink`, `ZipSections.*`, `ZipUtils.*`, `ApkSignerInfo.addWarning`, `ApkSigningBlockUtilsLite.toHex`, and CLI/printing helpers referenced in `next_functions`  
  — Generic utilities for password collection, IO abstraction, ZIP metadata, logging, and formatting; behaviorally important but structurally supportive.


4. PRIORITY REASSESSMENT
------------------------

For each function previously marked as “high” by the earlier model:

| Function ID | Previous priority | New priority | Rationale |
|------------|-------------------|--------------|-----------|
| `com.android.apksigner.ApkSignerTool.sign args_count=1` | high | **high** | Governs overall signing behavior, options semantics, and invokes core engines. |
| `com.android.apksigner.ApkSignerTool.verify args_count=1` | high | **high** | Governs overall verification behavior, including which checks run and how results are interpreted. |
| `com.android.apksigner.ApkSignerTool.getSignerConfig args_count=3` | high | **high** | Bridges UI-level signer parameters to engine-level signer configs, including lineage logic. |
| `com.android.apksigner.SignerParams.loadPrivateKeyAndCerts args_count=1` | high | **high** | Central policy for credential source selection and validation. |
| `com.android.apksigner.SignerParams.loadPrivateKeyAndCertsFromKeyStore args_count=1` | high | **high** | Main keystore-based key/cert extraction logic, including alias and provider handling. |
| `com.android.apksigner.SignerParams.loadKeyStoreFromFile args_count=3` | high | **medium** | Important but largely mechanical keystore loading and password iteration. |
| `com.android.apksigner.SignerParams.getKeyStoreKey args_count=3` | high | **medium** | Helper that loops over passwords to retrieve a key; no higher-level policy. |
| `com.android.apksigner.SignerParams.loadPrivateKeyAndCertsFromFiles args_count=1` | high | **high** | Core for file-based key/cert loading, including decryption and validation. |
| `com.android.apksigner.SignerParams.decryptPkcs8EncodedKey args_count=2` | high | **high** | Implements password-trial decryption loop for encrypted keys; central to file-based key handling. |
| `com.android.apksigner.SignerParams.loadPkcs8EncodedPrivateKey args_count=1` | high | **high** | Selects algorithm and constructs the `PrivateKey` from PKCS#8 data. |
| `com.android.apksig.ApkSigner.sign args_count=0` | high | **medium** | Primarily an IO wrapper delegating to the 3-arg signer; semantics live in the latter. |
| `com.android.apksig.ApkSigner.sign args_count=3` | high | **high** | Core signing algorithm and structure manipulation. |
| `com.android.apksig.ApkSignerEngine.outputJarEntries args_count=0` | high | **high** | Orchestrates V1-style manifest and signature entry generation. |
| `com.android.apksig.ApkSignerEngine.outputZipSections2 args_count=3` | high | **medium** | Simple delegator adding a constant flag; core logic is in `outputZipSectionsInternal`. |
| `com.android.apksig.internal.apk.v1.V1SchemeSigner.sign args_count=6` | high | **high** | High-level V1 signing orchestration. |
| `com.android.apksig.internal.apk.v1.V1SchemeSigner.signManifest args_count=5` | high | **high** | Implements creation of v1 signature JAR entries. |
| `com.android.apksig.internal.apk.v1.V1SchemeSigner.generateSignatureBlock args_count=2` | high | **high** | Cryptographic block creation for v1 signatures. |
| `com.android.apksig.internal.apk.v1.V1SchemeSigner.generateSignatureFile args_count=4` | high | **high** | Generates the v1 `.SF` content that underpins v1 verification. |
| `com.android.apksig.DefaultApkSignerEngine.outputZipSectionsInternal args_count=4` | high | **high** | Central coordination for V2/V3/source-stamp block creation and signing-block assembly. |
| `com.android.apksig.internal.apk.v2.V2SchemeSigner.generateApkSignatureSchemeV2Block args_count=7` | high | **high** | Top-level V2 signing block generator using computed digests. |
| `com.android.apksig.internal.apk.v2.V2SchemeSigner.generateApkSignatureSchemeV2Block args_count=4` | high | **high** | Lower-level V2 signing block construction; still core to scheme behavior. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtils.computeContentDigests args_count=5` | high | **high** | Shared digest engine used by multiple schemes and integrity checks. |
| `com.android.apksig.internal.apk.v3.V3SchemeSigner.generateApkSignatureSchemeV3BlockAndDigests args_count=0` | high | **high** | Orchestrates digest computation and block building for v3 scheme. |
| `com.android.apksig.internal.apk.v3.V3SchemeSigner.generateApkSignatureSchemeV3Block args_count=1` | high | **high** | Core construction of v3 signing block. |
| `com.android.apksig.internal.apk.stamp.V2SourceStampSigner.generateSourceStampBlock args_count=0` | high | **high** | Main generator of source-stamp data block. |
| `com.android.apksig.internal.apk.stamp.V2SourceStampSigner.getSignedDigestsFor args_count=4` | high | **high** | Selects and structures digest data for stamping; crucial to stamp semantics. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtils.generateSignaturesOverData args_count=2` | high | **high** | Core signing helper used for stamp data; cryptographic heart of that step. |
| `com.android.apksig.ApkVerifier.verify args_count=0` | high | **medium** | IO/`DataSource` wrapper; main verification logic is in the 1-arg overload. |
| `com.android.apksig.ApkVerifier.verify args_count=1` | high | **high** | Central multi-scheme verification logic. |
| `com.android.apksig.internal.apk.v2.V2SchemeVerifier.verify args_count=7` | high | **medium** | Slices APK and forwards to 10-arg core; important but mostly structural setup. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtils.findSignature args_count=4` | high | **medium** | Wrapper that delegates to `Lite.findSignature` and remaps exceptions. |
| `com.android.apksig.internal.apk.v2.V2SchemeVerifier.verify args_count=10` | high | **high** | Actual v2 scheme verification coordination (signers + integrity). |
| `com.android.apksig.internal.apk.v2.V2SchemeVerifier.parseSigners args_count=7` | high | **high** | Parses and validates v2 signer structures; central to interpreting v2 blocks. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtils.verifyIntegrity args_count=6` | high | **high** | Shared integrity verifier, implementing digest comparisons and alignment checks. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.findSignature args_count=3` | high | **high** | Real workhorse for discovering the signing block and scheme-specific sub-block. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.findApkSignatureSchemeBlock args_count=2` | high | **high** | Pinpoints a particular scheme block inside the signing block. |
| `com.android.apksig.apk.ApkUtilsLite.findApkSigningBlock args_count=2` | high | **high** | Finds the APK signing block as a whole; foundational to all v2/v3/stamp operations. |
| `com.android.apksig.internal.apk.v3.V3SchemeVerifier.verify args_count=0` | high | **high** | Full v3 verification controller (signer parsing, integrity, SDK-range rules, lineage). |
| `com.android.apksig.ApkVerifier.verifySourceStamp args_count=1` | high | **medium** | IO and error-wrapping shell; main logic is in the 2-arg version. |
| `com.android.apksig.ApkVerifier.verifySourceStamp args_count=2` | high | **high** | Core source-stamp verification driver (lookup, digest collection, invocation of scheme verifier). |
| `com.android.apksig.internal.apk.stamp.V2SourceStampVerifier.verify args_count=6` | high | **high** | Main evaluator for V2 source-stamp verification results. |
| `com.android.apksig.internal.apk.stamp.SourceStampVerifier.verifyV2SourceStamp args_count=7` | high | **high** | Central validation of source-stamp block and its signatures. |
| `com.android.apksig.internal.apk.stamp.SourceStampVerifier.verifySourceStampCertificate args_count=4` | high | **medium** | Certificate/digest validation helper; important but narrower in scope. |
| `com.android.apksig.internal.apk.stamp.SourceStampVerifier.verifySourceStampSignature args_count=6` | high | **high** | Signature-verification core for source stamps. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.readLengthPrefixedByteArray args_count=1` | high | **medium** | Generic buffer utility; essential for parsing but conceptually simple. |
| `com.android.apksig.internal.apk.ApkSigningBlockUtilsLite.getSignaturesToVerify args_count=4` | high | **medium** | Selection/filtering helper for signatures based on SDK range. |
| `com.android.apksig.ApkVerifier.getApkContentDigests args_count=7` | high | **medium** | Delegating wrapper; substantial work occurs in the 8-arg implementation. |
| `com.android.apksig.ApkVerifier.getApkContentDigests args_count=8` | high | **high** | Core logic to derive per-scheme content digests from signature blocks. |
| `com.android.apksig.internal.apk.v3.V3SchemeVerifier.parseSigners args_count=3` | high | **medium** | Builder/config wrapper around the 0-arg parser; main semantics live in that callee. |
| `com.android.apksig.internal.apk.v3.V3SchemeVerifier.parseSigners args_count=0` | high | **high** | Principal v3 signer parsing/validation routine. |


5. OPTIONAL INSIGHTS
---------------------

- The signing and verification subsystems both follow a clear *controller → engine → utility* layering: command-line controllers (`ApkSignerTool.sign/verify`) configure high-level engines (`ApkSigner`, `ApkVerifier`, `DefaultApkSignerEngine`), which in turn rely on shared lower-level utilities (`ApkSigningBlockUtils*`, ZIP helpers) for binary-structure handling.

- There is a recurring *stateful result aggregation* pattern: many verification routines write warnings/errors into result objects (`ApkSigResult`, signer info objects) and only decide “verified/not verified” at the end based on `containsErrors()`/`containsWarnings()`, rather than failing fast on the first issue.

- Several flows resemble a *two-phase process*: first parse and collect metadata (signers, digest algorithms, digests, manifest data), then perform cryptographic checks or emission based on that metadata. This shows up in V1 (manifest + signature files), V2/V3 (parse signers → `verifyIntegrity`), and source-stamp handling (gather digests → generate/verify stamp block).

- The heavy use of length-prefixed slices and scheme IDs, combined with utilities like `getLengthPrefixedSlice`, `readLengthPrefixedByteArray`, and “find” functions, indicates a well-structured binary container format with nested, tagged blocks; the code is organized around robust parsing and re-serialization of those blocks.