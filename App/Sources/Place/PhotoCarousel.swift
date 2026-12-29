import CampusModel
import SwiftUI
import UIKit

/// Swipeable photos of a door, each with its credit. Nothing at all for a door without any.
struct PhotoCarousel: View {
    let photos: [Door.Photo]
    let bundleURL: URL

    var body: some View {
        if !photos.isEmpty {
            TabView {
                ForEach(photos, id: \.path) { photo in
                    BundlePhoto(url: bundleURL.appendingPathComponent(photo.path))
                        .overlay(alignment: .topTrailing) { PhotoCredit(photo: photo) }  // clear of the page dots
                }
            }
            .tabViewStyle(.page(indexDisplayMode: photos.count > 1 ? .always : .never))
            // The shape the photos are cropped to, so all of each one shows.
            .aspectRatio(16 / 9, contentMode: .fit)
            .background(.fill.tertiary)
            .clipShape(.rect(cornerRadius: 14))
        }
    }
}

/// Who took it and its licence, opening the page it came from.
private struct PhotoCredit: View {
    let photo: Door.Photo

    var body: some View {
        Link(destination: photo.source) {
            Text("\(photo.by) · \(photo.license) · Cropped")
                .font(.caption2)
                .foregroundStyle(.white)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(.black.opacity(0.45), in: .capsule)
                .padding(8)
                .contentShape(.rect)
        }
        .accessibilityLabel("Photo by \(photo.by), \(photo.license), cropped")
        .accessibilityIdentifier("photoCredit")
    }
}

private struct BundlePhoto: View {
    let url: URL
    @State private var image: UIImage?

    var body: some View {
        Color.clear
            .overlay {
                if let image {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFill()
                }
            }
            .clipped()
            .accessibilityElement()
            .accessibilityLabel("Photo of the entrance")
            .accessibilityAddTraits(.isImage)
            .accessibilityIdentifier("doorPhoto")
            .task(id: url) {
                // Decode off the main thread, so the card slides up smoothly.
                image = await Task.detached(priority: .userInitiated) { [url] in
                    UIImage(contentsOfFile: url.path)?.preparingForDisplay()
                }.value
            }
    }
}
