import { File } from "expo-file-system";
import { ImageManipulator, SaveFormat } from "expo-image-manipulator";
import type { ImagePickerAsset } from "expo-image-picker";
import { Platform } from "react-native";
import { photoLimit, preparePhoto } from "./photoUpload";

export async function preparePickedPhoto(asset: ImagePickerAsset, panorama: boolean) {
  const source = asset.file ?? new File(asset.uri);
  return preparePhoto(asset, source, panorama, async (dimensions, quality) => {
    const context = ImageManipulator.manipulate(asset.uri);
    try {
      context.resize(dimensions);
      const image = await context.renderAsync();
      try {
        const result = await image.saveAsync({ format: SaveFormat.JPEG, compress: quality });
        if (result.uri === asset.uri) throw new Error("Expected a separate output file.");
        if (Platform.OS === "web") {
          try {
            const blob = await (await fetch(result.uri)).blob();
            return blob.size <= photoLimit ? await blob.arrayBuffer() : null;
          } finally {
            if (result.uri.startsWith("blob:")) URL.revokeObjectURL(result.uri);
          }
        }
        const output = new File(result.uri);
        try {
          return output.size <= photoLimit ? await output.arrayBuffer() : null;
        } finally {
          try { output.delete(); } catch { /* The OS may already have cleared this cache file. */ }
        }
      } finally {
        image.release();
      }
    } finally {
      context.release();
    }
  });
}
