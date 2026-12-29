import CommonCrypto
import CryptoKit
// Thin C ABI over Apple system libraries for the isolated Python child.
import Foundation

@_cdecl("uw_derive")
public func derive(
  _ password: UnsafePointer<Int8>, _ length: Int,
  _ salt: UnsafePointer<UInt8>, _ output: UnsafeMutablePointer<UInt8>
) -> Int32 {
  CCKeyDerivationPBKDF(
    CCPBKDFAlgorithm(kCCPBKDF2), password, length, salt, 16,
    CCPseudoRandomAlgorithm(kCCPRFHmacAlgSHA256), 600000, output, 32)
}

private func dataKey(_ root: UnsafeRawPointer) -> SymmetricKey {
  HKDF<SHA256>.deriveKey(
    inputKeyMaterial: SymmetricKey(data: Data(bytes: root, count: 32)),
    info: Data("UNWIND local history 1".utf8), outputByteCount: 32)
}

@_cdecl("uw_index")
public func indexTag(
  _ root: UnsafeRawPointer, _ data: UnsafeRawPointer,
  _ length: Int, _ output: UnsafeMutablePointer<UInt8>
) -> Int32 {
  guard length >= 0 else { return -1 }
  let key = HKDF<SHA256>.deriveKey(
    inputKeyMaterial: SymmetricKey(data: Data(bytes: root, count: 32)),
    info: Data("UNWIND storage index 1".utf8), outputByteCount: 32)
  let tag = HMAC<SHA256>.authenticationCode(for: Data(bytes: data, count: length), using: key)
  Data(tag).copyBytes(to: output, count: 32)
  return 0
}

// AES.GCM.SealedBox.combined includes a fresh 12-byte nonce and a 16-byte tag.
// The associated data binds each payload to its role and record identifier.
@_cdecl("uw_box")
public func vaultBox(
  _ sealing: Int32, _ root: UnsafeRawPointer, _ input: UnsafeRawPointer,
  _ length: Int, _ context: UnsafeRawPointer, _ contextLength: Int,
  _ output: UnsafeMutablePointer<UInt8>, _ capacity: Int
) -> Int32 {
  guard length >= 0, contextLength > 0, capacity >= 0 else { return -1 }
  do {
    let bytes = Data(bytes: input, count: length)
    let domain = Data(bytes: context, count: contextLength)
    let key = dataKey(root)
    let result: Data
    if sealing == 1 {
      guard let sealed = try AES.GCM.seal(bytes, using: key, authenticating: domain).combined else {
        return -1
      }
      result = sealed
    } else {
      let box = try AES.GCM.SealedBox(combined: bytes)
      result = try AES.GCM.open(box, using: key, authenticating: domain)
    }
    guard result.count == capacity else { return -1 }
    if capacity > 0 { result.copyBytes(to: output, count: capacity) }
    return 0
  } catch {
    return -1
  }
}
