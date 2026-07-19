#!/usr/bin/env swift
import Foundation
import ImageIO
import Vision

struct OCRResult: Codable {
    let path: String
    let text: String
    let metadata: String
    let hasGPS: Bool
    let mediaType: String
    let frameCount: Int
}

enum OCRFailure: Error {
    case unreadableImage(String)
    case missingCGImage(String)
    case missingMetadata(String)
}

func inspectImage(at path: String) throws -> OCRResult {
    let url = URL(fileURLWithPath: path)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
        throw OCRFailure.unreadableImage(path)
    }
    let frameCount = CGImageSourceGetCount(source)
    guard frameCount > 0,
          let cgImage = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        throw OCRFailure.missingCGImage(path)
    }
    guard let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil)
            as? [CFString: Any] else {
        throw OCRFailure.missingMetadata(path)
    }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.recognitionLanguages = ["ko-KR", "en-US"]
    try VNImageRequestHandler(cgImage: cgImage, options: [:]).perform([request])
    let text = (request.results ?? [])
        .compactMap { $0.topCandidates(1).first?.string }
        .joined(separator: "\n")

    return OCRResult(
        path: path,
        text: text,
        metadata: String(describing: properties),
        hasGPS: properties[kCGImagePropertyGPSDictionary] != nil,
        mediaType: (CGImageSourceGetType(source) as String?) ?? "",
        frameCount: frameCount
    )
}

do {
    guard CommandLine.arguments.count > 1 else {
        fputs("image path required\n", stderr)
        exit(2)
    }
    let results = try CommandLine.arguments.dropFirst().map(inspectImage)
    let data = try JSONEncoder().encode(results)
    print(String(decoding: data, as: UTF8.self))
} catch {
    // Never echo paths, OCR text, metadata or framework error details.
    fputs("image OCR failed\n", stderr)
    exit(2)
}
