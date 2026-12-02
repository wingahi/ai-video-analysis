import { apiDelete } from "./http";

export function deleteVideo(videoId: string): Promise<{ videoId: string; status: string }> {
  return apiDelete<{ videoId: string; status: string }>(
    `/api/v1/videos/${encodeURIComponent(videoId)}`,
  );
}
