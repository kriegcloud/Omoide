import {
  Box,
  Typography,
  IconButton,
  Tooltip,
  Link,
} from "@mui/material";
import Vrpano from "@mui/icons-material/Vrpano";
import Delete from "@mui/icons-material/Delete";
import DeleteForever from "@mui/icons-material/DeleteForever";
import FolderOpen from "@mui/icons-material/FolderOpen";
import OpenInNew from "@mui/icons-material/OpenInNew";
import Favorite from "@mui/icons-material/Favorite";
import FavoriteBorder from "@mui/icons-material/FavoriteBorder";
import EditIcon from "@mui/icons-material/Edit";
import SaveAlt from "@mui/icons-material/SaveAlt";
import PhotoFilter from "@mui/icons-material/PhotoFilter";
import { Button } from "@mui/material";
import { Link as RouterLink } from "react-router-dom";
import { Media } from "../types";
import config from "../config";
import { BinaryNavigationControls } from "./BinaryNavigationControls";
import { setMediaFavorite } from "../services/mediaActions";
import MediaCardMenu from "./MediaCardMenu";
const ERROR_COLOR = "error.main";

/** Heading id the viewer dialog names itself by (review R1-02). */
export const MEDIA_VIEWER_TITLE_ID = "media-viewer-title";

interface MediaHeaderProps {
  media: Media;
  tingeAvailable?: boolean;
  onOpenTinge?: () => void;
  onExportXmp?: () => void;
  onOpenDialog: (type: "convert" | "deleteRecord" | "deleteFile") => void;
  isBinary?: boolean;
  onOpenFolder?: (mediaId: number) => void;
  onOpenFile?: (mediaId: number) => void;
  onFavoriteChange?: (media: Media) => void;
  mediaListKey?: string;
  onDeleted?: () => void;
  onEdit?: () => void;
}

export function MediaHeader({
  media,
  tingeAvailable,
  onOpenTinge,
  onExportXmp,
  onOpenDialog,
  isBinary = false,
  onOpenFolder,
  onOpenFile,
  onFavoriteChange,
  mediaListKey,
  onDeleted,
  onEdit,
}: MediaHeaderProps) {
  const filename = media ? media.filename : "File not found!";
  const isVideo = typeof media?.duration === "number";

  const handleToggleFavorite = () => {
    if (!media) return;
    const next = !media.is_favorite;
    onFavoriteChange?.({ ...media, is_favorite: next });
    setMediaFavorite(media.id, next).catch(() => {
      onFavoriteChange?.({ ...media, is_favorite: !next });
    });
  };

  return (
    <Box
      sx={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        flexWrap: { xs: "wrap", sm: "nowrap" },
        gap: 2,
        mb: 2,
        width: "100%",
      }}
    >
      <Box
        sx={{
          flex: { xs: "none", sm: 1 },
          minWidth: 0,
          width: { xs: "100%", sm: "auto" },
          textAlign: "left",
          mb: { xs: 1, sm: 0 },
        }}
      >
        <Typography
          variant="h4"
          component="h1"
          id={MEDIA_VIEWER_TITLE_ID}
          noWrap
          sx={{
            fontSize: "clamp(1.25rem, 4vw, 1.75rem)",
          }}
        >
          {filename}
        </Typography>
        {media.derived_from_id && (
          <Link component={RouterLink} to={`/medium/${media.derived_from_id}`} variant="body2">View RAW original</Link>
        )}
      </Box>
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 1,
          flexShrink: 0,
        }}
      >
        <BinaryNavigationControls variant="overlay" />
        {!config.PRESENTATION_MODE && !isVideo && (
          <Button
            variant="outlined"
            size="small"
            startIcon={<EditIcon />}
            onClick={onEdit}
          >
            Edit
          </Button>
        )}
        {!config.PRESENTATION_MODE && media && (
          <MediaCardMenu
            media={media}
            mediaListKey={mediaListKey}
            onMediaChange={(updated) => onFavoriteChange?.({ ...media, ...updated })}
            onDeleted={onDeleted}
          />
        )}
        {!config.PRESENTATION_MODE && media && (
          <Tooltip title="Export XMP sidecar"><IconButton aria-label="Export XMP sidecar" onClick={onExportXmp} size="small"><SaveAlt /></IconButton></Tooltip>
        )}
        {!config.PRESENTATION_MODE && tingeAvailable && (
          <Tooltip title="Open in Tinge"><IconButton aria-label="Open in Tinge" onClick={onOpenTinge} size="small"><PhotoFilter /></IconButton></Tooltip>
        )}
        {!config.PRESENTATION_MODE && media && (
          <Tooltip title={media.is_favorite ? "Remove favorite" : "Mark as favorite"}>
            <IconButton
              onClick={handleToggleFavorite}
              size="small"
              sx={{ color: media.is_favorite ? ERROR_COLOR : undefined }}
            >
              {media.is_favorite ? <Favorite /> : <FavoriteBorder />}
            </IconButton>
          </Tooltip>
        )}
        {!config.PRESENTATION_MODE && isBinary && media && (
          <>
            <Tooltip title="Open file">
              <IconButton onClick={() => onOpenFile?.(media.id)} color="primary" size="small">
                <OpenInNew />
              </IconButton>
            </Tooltip>
            <Tooltip title="Open folder">
              <IconButton onClick={() => onOpenFolder?.(media.id)} color="primary" size="small">
                <FolderOpen />
              </IconButton>
            </Tooltip>
          </>
        )}
        {!config.PRESENTATION_MODE && (
          <>
            {media && isVideo && (
              <Tooltip title="Convert">
                <IconButton onClick={() => onOpenDialog("convert")} color="primary" size="small">
                  <Vrpano />
                </IconButton>
              </Tooltip>
            )}
            <Tooltip title="Remove from library">
              <IconButton onClick={() => onOpenDialog("deleteRecord")} sx={{ color: ERROR_COLOR }} size="small">
                <Delete />
              </IconButton>
            </Tooltip>
            <Tooltip title="Delete file">
              <IconButton onClick={() => onOpenDialog("deleteFile")} sx={{ color: ERROR_COLOR }} size="small">
                <DeleteForever />
              </IconButton>
            </Tooltip>
          </>
        )}
      </Box>
    </Box>
  );
}
