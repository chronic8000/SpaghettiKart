#include "BetterTextureFactory.h"
#include "fast/resource/type/Texture.h"
#include "spdlog/spdlog.h"
#include <stb_image.h>
#include <ship/Context.h>
#include "ship/resource/archive/ArchiveManager.h"
#include "ship/resource/ResourceManager.h"
#include <climits>

namespace MK64 {
namespace {

std::shared_ptr<Fast::Texture> LoadReplacement(const std::shared_ptr<Ship::ResourceInitData>& initData) {
    auto resources = Ship::Context::GetRawInstance()->GetResourceManager();
    auto archives = resources->GetArchiveManager();
    std::string path = initData->Path;
    path.reserve(path.size() + 5);
    for (const char* ext : { ".png", ".PNG", ".jpg", ".JPG", ".jpeg", ".JPEG", ".bmp", ".BMP" }) {
        path.resize(initData->Path.size());
        path += ext;
        // LoadFile inserts missing keys into the archive map. Avoid doing that
        // for every optional extension (including ordinary non-HD textures).
        if (!archives->HasFile(path)) {
            continue;
        }
        auto file = resources->LoadFileProcess(path);
        if (!file || !file->Buffer || file->Buffer->empty() || file->Buffer->size() > INT_MAX) {
            SPDLOG_WARN("Invalid replacement file: {}", path);
            continue;
        }
        const auto* data = reinterpret_cast<const stbi_uc*>(file->Buffer->data());
        const int size = static_cast<int>(file->Buffer->size());
        int width, height, channels;
        if (!stbi_info_from_memory(data, size, &width, &height, &channels) ||
            width <= 0 || height <= 0 || width > 16384 || height > 16384) {
            SPDLOG_WARN("Invalid replacement dimensions: {}", path);
            continue;
        }
        // Fast::Texture normally uses delete[]. stb uses its own allocator.
        auto texture = std::shared_ptr<Fast::Texture>(new Fast::Texture(initData), [](Fast::Texture* tex) {
            stbi_image_free(tex->ImageData);
            tex->ImageData = nullptr;
            delete tex;
        });
        texture->ImageData = stbi_load_from_memory(data, size, &width, &height, nullptr, STBI_rgb_alpha);
        if (!texture->ImageData) {
            SPDLOG_WARN("Failed to decode replacement: {}", path);
            continue;
        }
        texture->Width = width;
        texture->Height = height;
        texture->Type = Fast::TextureType::RGBA32bpp;
        texture->ImageDataSize = width * height * 4;
        texture->Flags = TEX_FLAG_LOAD_AS_IMG;
        return texture;
    }
    return nullptr;
}

std::shared_ptr<Fast::Texture> ReadTexture(const std::shared_ptr<Ship::File>& file,
                                           const std::shared_ptr<Ship::ResourceInitData>& initData, bool version1) {
    if (auto replacement = LoadReplacement(initData)) {
        return replacement;
    }
    auto texture = std::make_shared<Fast::Texture>(initData);
    auto reader = std::get<std::shared_ptr<Ship::BinaryReader>>(file->Reader);
    const size_t start = reader->GetBaseAddress();
    if (start > file->Buffer->size() || file->Buffer->size() - start < (version1 ? 28u : 16u)) {
        SPDLOG_ERROR("Truncated texture header: {}", initData->Path);
        return nullptr;
    }
    texture->Type = static_cast<Fast::TextureType>(reader->ReadUInt32());
    const auto width = reader->ReadUInt32();
    const auto height = reader->ReadUInt32();
    if (version1) {
        texture->Flags = reader->ReadUInt32();
        texture->HByteScale = reader->ReadFloat();
        texture->VPixelScale = reader->ReadFloat();
    }
    texture->ImageDataSize = reader->ReadUInt32();
    const size_t offset = reader->GetBaseAddress();
    if (width > UINT16_MAX || height > UINT16_MAX || texture->ImageDataSize > file->Buffer->size() - offset ||
        ((texture->Flags & TEX_FLAG_LOAD_AS_IMG) &&
         (!width || !height || uint64_t(width) * height * 4 > texture->ImageDataSize))) {
        SPDLOG_ERROR("Invalid texture payload: {}", initData->Path);
        return nullptr;
    }
    texture->Width = width;
    texture->Height = height;
    // Keep the original archive buffer alive instead of copying all pixels.
    texture->mImageBuffer = file->Buffer;
    texture->ImageData = reinterpret_cast<uint8_t*>(file->Buffer->data() + offset);
    return texture;
}
} // namespace

std::shared_ptr<Ship::IResource>
ResourceFactoryBinaryTextureV0::ReadResource(std::shared_ptr<Ship::File> file,
                                             std::shared_ptr<Ship::ResourceInitData> initData) {
    return FileHasValidFormatAndReader(file, initData) ? ReadTexture(file, initData, false) : nullptr;
}

std::shared_ptr<Ship::IResource>
ResourceFactoryBinaryTextureV1::ReadResource(std::shared_ptr<Ship::File> file,
                                             std::shared_ptr<Ship::ResourceInitData> initData) {
    return FileHasValidFormatAndReader(file, initData) ? ReadTexture(file, initData, true) : nullptr;
}
} // namespace MK64
