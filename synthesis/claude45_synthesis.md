# REVERSE ENGINEERING ANALYSIS

## 1. GLOBAL OVERVIEW

This program is an **APK signing and verification tool** for Android packages. The architecture follows a clear command-line tool pattern with a main dispatcher routing to two primary operations: **sign** and **verify**. The tool supports multiple Android signature schemes (V1/JAR, V2, V3, V3.1, V4) and includes source stamp functionality for tracking APK provenance.

The **signing flow** follows a multi-stage pipeline: (1) credential loading from keystores or files, (2) APK structure parsing to identify ZIP sections, (3) digest computation over APK contents, (4) signature generation using configured schemes, and (5) APK reassembly with embedded signing blocks. Credential loading exhibits a clear strategy pattern, branching between keystore-based and file-based key retrieval, with password retry logic for both paths.

The **verification flow** mirrors signing but in reverse: (1) APK structure parsing to locate signing blocks, (2) signature block extraction and parsing, (3) signer certificate validation, (4) integrity verification via digest recomputation and comparison, and (5) cross-scheme consistency checks. Verification supports multiple schemes simultaneously and validates that newer schemes (V2/V3) are consistent with legacy V1 signatures when both are present.

**Data flow** is predominantly unidirectional: raw bytes → parsed structures → cryptographic operations → serialized output. The tool uses a DataSource/DataSink abstraction for I/O, allowing file-based or in-memory operation. Signing blocks are constructed as nested length-prefixed structures, following the APK Signing Block format specification. Content digests are computed over three APK sections: (1) ZIP entries before signing block, (2) central directory, and (3) end-of-central-directory record.

**Modular boundaries** are well-defined: `ApkSignerTool` handles CLI and orchestration; `SignerParams` manages credential loading; `ApkSigner`/`ApkVerifier` coordinate high-level operations; scheme-specific packages (`v1`, `v2`, `v3`, `stamp`) implement cryptographic logic; `ApkSigningBlockUtils` provides shared primitives for block parsing and digest computation. The architecture supports extensibility through scheme versioning and provider installation.

**Repeated patterns** include: length-prefixed binary parsing throughout signature block handling, password retry loops in credential loading, digest algorithm iteration for multi-algorithm support, exception wrapping at module boundaries, and result object accumulation for error/warning collection during verification.

## 2. EXECUTION FLOWS

### Flow: com.android.apksigner.ApkSignerTool.main
1. **main** → Parses command-line arguments and dispatches to subcommand (sign/verify/rotate/lineage)
2. **sign** → Orchestrates APK signing: parses signing parameters, configures schemes, invokes signing engine
3. **getSignerConfig** → Converts signer parameters into cryptographic configuration objects
4. **loadPrivateKeyAndCerts** → Routes to keystore or file-based credential loading
5. **loadPrivateKeyAndCertsFromKeyStore** → Loads keystore, resolves alias, extracts key and certificate chain
6. **loadKeyStoreFromFile** → Attempts keystore loading with password retry logic
7. **getKeyStoreKey** → Retrieves private key from keystore with password retry
8. **loadPrivateKeyAndCertsFromFiles** → Loads private key and certificates from separate files
9. **decryptPkcs8EncodedKey** → Decrypts password-protected PKCS#8 keys with retry
10. **loadPkcs8EncodedPrivateKey** → Attempts key loading with RSA/EC/DSA algorithm fallback
11. **ApkSigner.sign (0-arg)** → Prepares I/O sources and delegates to core signing
12. **ApkSigner.sign (3-arg)** → Parses APK structure, processes entries, generates signatures, writes output
13. **outputJarEntries** → Generates V1/JAR signature entries (MANIFEST.MF, .SF, .RSA/.DSA/.EC)
14. **V1SchemeSigner.sign** → Validates signer count, generates manifest, delegates to signing
15. **V1SchemeSigner.signManifest** → Creates signature file and signature block for each signer
16. **outputZipSections2** → Wrapper for signing block generation
17. **outputZipSectionsInternal** → Orchestrates V2/V3/stamp block generation and aggregation
18. **V2SchemeSigner.generateApkSignatureSchemeV2Block** → Computes digests and generates V2 signing block
19. **V3SchemeSigner.generateApkSignatureSchemeV3BlockAndDigests** → Computes digests and generates V3 signing block
20. **V2SourceStampSigner.generateSourceStampBlock** → Generates source stamp block with certificate and signed digests

### Flow: com.android.apksigner.ApkSignerTool.verify
1. **verify** → Parses verification parameters, invokes verification engine, reports results
2. **ApkVerifier.verify (0-arg)** → Prepares APK data source and delegates to core verification
3. **ApkVerifier.verify (1-arg)** → Coordinates multi-scheme verification, checks consistency, validates SDK requirements
4. **V2SchemeVerifier.verify (7-arg)** → Extracts APK sections and delegates to detailed V2 verification
5. **V2SchemeVerifier.verify (10-arg)** → Parses V2 signers and verifies APK integrity
6. **V2SchemeVerifier.parseSigners** → Extracts and validates signer structures from V2 block
7. **ApkSigningBlockUtils.verifyIntegrity** → Recomputes content digests and compares against signer claims
8. **ApkSigningBlockUtils.findSignature** → Locates signature block by ID in APK signing block
9. **ApkSigningBlockUtilsLite.findSignature** → Parses APK signing block structure and extracts scheme block
10. **V3SchemeVerifier.verify** → Parses V3 signers, verifies integrity, validates SDK ranges, consolidates lineages
11. **verifySourceStamp (1-arg)** → Prepares data source for source stamp verification
12. **verifySourceStamp (2-arg)** → Locates stamp certificate, collects scheme digests, verifies stamp signature
13. **V2SourceStampVerifier.verify** → Delegates to core stamp verification logic
14. **SourceStampVerifier.verifyV2SourceStamp** → Validates stamp certificate and signature against scheme digests
15. **SourceStampVerifier.verifySourceStampCertificate** → Parses certificate and validates digest
16. **SourceStampVerifier.verifySourceStampSignature** → Cryptographically verifies stamp signatures
17. **getApkContentDigests (7-arg)** → Wrapper for digest extraction
18. **getApkContentDigests (8-arg)** → Extracts content digests from V2/V3 signer blocks for stamp verification
19. **V3SchemeVerifier.parseSigners (3-arg)** → Configures verifier and triggers signer parsing

## 3. CORE vs SUPPORT CODE

### Core Logic Functions
- **ApkSigner.sign (3-arg)** - Main signing orchestrator: processes APK structure, applies signatures, writes output
- **outputZipSectionsInternal** - Signature block generation coordinator: invokes scheme-specific signers, aggregates blocks
- **V1SchemeSigner.signManifest** - V1 signature generation: creates .SF and signature blocks
- **V2SchemeSigner.generateApkSignatureSchemeV2Block** - V2 signature generation: computes digests, signs content
- **V3SchemeSigner.generateApkSignatureSchemeV3BlockAndDigests** - V3 signature generation with lineage support
- **V2SourceStampSigner.generateSourceStampBlock** - Source stamp generation: signs scheme digests
- **ApkVerifier.verify (1-arg)** - Main verification orchestrator: coordinates multi-scheme checks, validates consistency
- **V2SchemeVerifier.verify (10-arg)** - V2 verification core: parses signers, verifies integrity
- **V3SchemeVerifier.verify** - V3 verification core: validates SDK ranges, consolidates lineages
- **ApkSigningBlockUtils.verifyIntegrity** - Digest recomputation and comparison engine
- **V2SchemeVerifier.parseSigners** - V2 signer structure parser and validator
- **SourceStampVerifier.verifyV2SourceStamp** - Source stamp cryptographic verification
- **SourceStampVerifier.verifySourceStampSignature** - Signature verification against public key
- **decryptPkcs8EncodedKey** - Cryptographic key decryption with PBE
- **loadPkcs8EncodedPrivateKey** - Multi-algorithm private key instantiation

### Supporting Code
- **ApkSignerTool.main** - CLI dispatcher: argument parsing, subcommand routing
- **ApkSignerTool.sign** - Parameter parser and configuration builder for signing
- **ApkSignerTool.verify** - Parameter parser and result formatter for verification
- **getSignerConfig** - Configuration object builder: assembles signer config from parameters
- **loadPrivateKeyAndCerts** - Routing function: selects keystore vs file loading strategy
- **loadPrivateKeyAndCertsFromKeyStore** - Keystore loader: handles provider setup, alias resolution
- **loadKeyStoreFromFile** - File I/O wrapper with password retry
- **getKeyStoreKey** - Key extraction wrapper with password retry
- **loadPrivateKeyAndCertsFromFiles** - File-based credential loader: reads key and cert files
- **ApkSigner.sign (0-arg)** - I/O preparation wrapper: opens files, delegates to core
- **outputJarEntries** - V1 entry generation coordinator: delegates to V1SchemeSigner
- **V1SchemeSigner.sign** - V1 validation and delegation wrapper
- **outputZipSections2** - Trivial wrapper adding boolean flag
- **ApkVerifier.verify (0-arg)** - I/O preparation wrapper: opens files, delegates to core
- **V2SchemeVerifier.verify (7-arg)** - APK section slicer: prepares data for verification
- **ApkSigningBlockUtils.findSignature** - Exception translation wrapper
- **ApkSigningBlockUtilsLite.findSignature** - Signing block locator and parser
- **verifySourceStamp (1-arg)** - I/O preparation and error handling wrapper
- **verifySourceStamp (2-arg)** - Stamp verification orchestrator: collects digests, delegates verification
- **V2SourceStampVerifier.verify** - Verification wrapper with error aggregation
- **SourceStampVerifier.verifySourceStampCertificate** - Certificate parser and digest validator
- **getApkContentDigests (7-arg)** - Parameter forwarding wrapper
- **getApkContentDigests (8-arg)** - Digest extraction coordinator: routes by scheme version
- **V3SchemeVerifier.parseSigners (3-arg)** - Verifier builder and delegation wrapper

## 4. PRIORITY REASSESSMENT

| Function ID | Original Priority | Justified? | Corrected Priority | Rationale |
|-------------|------------------|------------|-------------------|-----------|
| loadPrivateKeyAndCerts | High | **Yes** | High | Critical routing point for credential loading; determines security material source |
| loadPrivateKeyAndCertsFromKeyStore | High | **Yes** | High | Complex keystore handling with provider setup, alias resolution, password management |
| loadKeyStoreFromFile | High | **No** | Medium | Simple file I/O with retry loop; no cryptographic logic or complex parsing |
| getKeyStoreKey | High | **No** | Medium | Simple key extraction with retry; wrapper around KeyStore.getKey() |
| loadPrivateKeyAndCertsFromFiles | High | **Yes** | High | Handles encrypted key decryption and certificate parsing; security-critical |
| decryptPkcs8EncodedKey | High | **Yes** | High | Implements cryptographic decryption; core security function |
| loadPkcs8EncodedPrivateKey | High | **Yes** | High | Multi-algorithm key instantiation; critical for key loading success |
| ApkSigner.sign (0-arg) | High | **No** | Low | Trivial I/O wrapper; no logic beyond file opening |
| ApkSigner.sign (3-arg) | High | **Yes** | High | Main signing orchestrator; complex APK processing and signature application |
| outputJarEntries | High | **No** | Medium | Coordinator that delegates to V1SchemeSigner; limited intrinsic logic |
| V1SchemeSigner.sign | High | **No** | Low | Validation wrapper; delegates immediately to signManifest |
| V1SchemeSigner.signManifest | High | **Yes** | High | Generates cryptographic signatures for V1 scheme |
| outputZipSections2 | High | **No** | Low | Trivial wrapper adding boolean parameter |
| outputZipSectionsInternal | High | **Yes** | High | Orchestrates multi-scheme signing block generation; complex coordination |
| V2SchemeSigner.generateApkSignatureSchemeV2Block | High | **Yes** | High | Core V2 signing logic with digest computation |
| V3SchemeSigner.generateApkSignatureSchemeV3BlockAndDigests | High | **Yes** | High | Core V3 signing logic with lineage support |
| V2SourceStampSigner.generateSourceStampBlock | High | **Yes** | High | Generates cryptographic source stamp |
| ApkVerifier.verify (0-arg) | High | **No** | Low | Trivial I/O wrapper; no verification logic |
| ApkVerifier.verify (1-arg) | High | **Yes** | High | Main verification orchestrator; multi-scheme coordination and consistency checks |
| V2SchemeVerifier.verify (7-arg) | High | **No** | Medium | APK section slicer; delegates to actual verification |
| V2SchemeVerifier.verify (10-arg) | High | **Yes** | High | Core V2 verification with signer parsing and integrity checks |
| V2SchemeVerifier.parseSigners | High | **Yes** | High | Parses and validates V2 signer structures |
| ApkSigningBlockUtils.verifyIntegrity | High | **Yes** | High | Cryptographic integrity verification via digest comparison |
| ApkSigningBlockUtils.findSignature | High | **No** | Low | Exception translation wrapper; no intrinsic logic |
| ApkSigningBlockUtilsLite.findSignature | High | **Yes** | High | Parses APK signing block structure; critical for signature location |
| V3SchemeVerifier.verify | High | **Yes** | High | Core V3 verification with SDK validation and lineage consolidation |
| verifySourceStamp (1-arg) | High | **No** | Low | I/O wrapper with error handling; no verification logic |
| verifySourceStamp (2-arg) | High | **Yes** | High | Orchestrates stamp verification with digest collection |
| V2SourceStampVerifier.verify | High | **No** | Medium | Wrapper with error aggregation; delegates to core verifier |
| SourceStampVerifier.verifyV2SourceStamp | High | **Yes** | High | Core stamp verification logic with certificate and signature checks |
| SourceStampVerifier.verifySourceStampCertificate | High | **Yes** | High | Certificate parsing and digest validation |
| SourceStampVerifier.verifySourceStampSignature | High | **Yes** | High | Cryptographic signature verification |
| getApkContentDigests (7-arg) | High | **No** | Low | Trivial parameter forwarding wrapper |
| getApkContentDigests (8-arg) | High | **Yes** | High | Extracts digests from signer blocks; critical for stamp verification |
| V3SchemeVerifier.parseSigners (3-arg) | High | **No** | Medium | Builder configuration wrapper; delegates to actual parser |

## 5. OPTIONAL INSIGHTS

- **Password Retry Pattern**: Both `loadKeyStoreFromFile` and `getKeyStoreKey` implement identical retry loops over password lists, catching exceptions and tracking the last failure. This pattern also appears in `decryptPkcs8EncodedKey`, suggesting a common credential-handling strategy.

- **Length-Prefixed Binary Protocol**: Signature blocks use consistent length-prefixed encoding (4-byte little-endian length followed by data). Functions like `getLengthPrefixedSlice` and `readLengthPrefixedByteArray` appear throughout parsing code, indicating a structured binary format similar to Protocol Buffers or custom TLV encoding.

- **Multi-Algorithm Fallback**: `loadPkcs8EncodedPrivateKey` attempts RSA → EC → DSA in sequence, catching `InvalidKeySpecException` for each. This pattern handles unknown key types gracefully without requiring explicit algorithm specification.

- **Result Object Accumulation**: Verification functions populate result objects with errors/warnings rather than throwing exceptions immediately. This allows complete validation reporting (e.g., `ApkSignerInfo.addWarning`, `result.containsErrors()`), resembling a validation framework pattern.

- **Digest Algorithm Iteration**: Signing and verification iterate over multiple digest algorithms (SHA-256, SHA-512, etc.) to support different Android versions. The `contentDigestsToVerify` map pattern appears in both signing and verification flows.

- **Scheme Version Routing**: Both signing and verification use scheme version numbers (1, 2, 3, 31) to route to version-specific implementations. The V3 verifier handles both scheme 3 and 3.1 (rotation support), suggesting evolutionary versioning.

- **APK Structure Awareness**: The code consistently operates on three APK sections: (1) ZIP entries before signing block, (2) central directory, and (3) EOCD. This tripartite structure appears in digest computation, integrity verification, and signing block insertion.

- **Certificate Chain Validation**: Verification checks certificate consistency across schemes (V1 vs V2, V2 vs V3) and validates that the same certificate chain is used. This cross-scheme validation prevents downgrade attacks.

- **Source Stamp as Meta-Signature**: Source stamp signs the digests of other signature schemes rather than APK content directly. This creates a signature-of-signatures pattern for provenance tracking without interfering with existing signatures.

- **Alignment Constraints**: The code enforces 4KB alignment for APK signing blocks when verity digests are present (`VERITY_CHUNKED_SHA256`), suggesting integration with Android's fs-verity feature for page-aligned verification.
