"""Tenant-owned album references. Audio objects remain owned by tracks."""
from typing import List, Optional
import secrets
from fastapi import Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator
from relationships import relationship_write
from operations import audited


class AlbumIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr = Field(min_length=1, max_length=120)
    customer_id: Optional[str] = None

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        if not value.strip(): raise ValueError("Albüm adı gerekli")
        return value.strip()


class AlbumUpdate(AlbumIn):
    pass


class AlbumTracks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track_ids: List[StrictStr] = Field(min_length=1, max_length=500)


class AlbumSelection(AlbumTracks):
    track_ids: List[StrictStr] = Field(default_factory=list, max_length=500)
    album_id: StrictStr
    whole_album: bool = False
    branch_id: Optional[StrictStr] = None


async def require_album(api, aid, cid):
    if not aid: return None
    album = await api["scoped_db"]().albums.find_one({"id": aid, "customer_id": cid}, {"_id": 0})
    if not album: raise HTTPException(404, "Albüm bulunamadı")
    return album


async def resolved_tracks(api, playlist):
    """Static order first, then album order and stable creation order; de-duplicate."""
    ids = playlist.get("track_ids", [])
    albums = playlist.get("album_ids", [])
    rows = await api["scoped_db"]().tracks.find({"customer_id": playlist["customer_id"], "$or": [
        {"id": {"$in": ids}}, {"album_id": {"$in": albums}}]}, {"_id": 0}).to_list(None)
    by_id = {t["id"]: t for t in rows}
    ordered = [by_id[tid] for tid in ids if tid in by_id]
    for aid in albums:
        ordered.extend(sorted((t for t in rows if t.get("album_id") == aid), key=lambda t: (t.get("created_at", ""), t["id"])))
    seen = set()
    return [t for t in ordered if not (t["id"] in seen or seen.add(t["id"]))]


async def annotate_playlist_counts(api, playlists):
    dynamic = [p for p in playlists if p.get("album_ids")]
    rows = await api["scoped_db"]().tracks.find({"$or": [
        {"customer_id": p["customer_id"], "$or": [{"id": {"$in": p.get("track_ids", [])}},
                                                  {"album_id": {"$in": p["album_ids"]}}]} for p in dynamic]},
        {"_id": 0, "id": 1, "album_id": 1, "customer_id": 1}).to_list(None) if dynamic else []
    for playlist in playlists:
        playlist["track_count"] = len({t["id"] for t in rows if t["customer_id"] == playlist["customer_id"]
            and (t["id"] in playlist.get("track_ids", []) or t.get("album_id") in playlist.get("album_ids", []))}) if playlist.get("album_ids") else len(playlist.get("track_ids", []))


def install(api, router):
    def db(): return api["scoped_db"]()

    @router.get("/albums")
    async def list_albums(customer_id: Optional[str] = None, limit: Optional[int] = Query(None, ge=1, le=500),
                          offset: int = Query(0, ge=0), response: Response = None,
                          user: dict = Depends(api["get_current_user"])):
        q = api["tenant_query"](user, {"customer_id": customer_id} if user["role"] == "xras" and customer_id else {})
        rows = await api["list_page"](db().albums, q, {"_id": 0}, limit, offset, response)
        counts = await db().tracks.aggregate([{"$match": {"$or": [
            {"customer_id": a["customer_id"], "album_id": a["id"]} for a in rows]}},
            {"$group": {"_id": {"cid": "$customer_id", "aid": "$album_id"}, "count": {"$sum": 1}}}]).to_list(None) if rows else []
        by_album = {(r["_id"]["cid"], r["_id"]["aid"]): r["count"] for r in counts}
        for album in rows: album["track_count"] = by_album.get((album["customer_id"], album["id"]), 0)
        return rows

    @router.post("/albums", status_code=201)
    @relationship_write(api, "albums")
    @audited(api, "albums")
    async def create_album(body: AlbumIn, user: dict = Depends(api["get_current_user"])):
        cid = api["resolve_customer_id"](user, body.customer_id)
        await api["require_customer"](cid)
        doc = {"id": secrets.token_hex(8), "customer_id": cid, "name": body.name, "created_at": api["now_iso"]()}
        await api["insert_customer_document"]("albums", doc)
        return doc

    @router.patch("/albums/{aid}")
    @relationship_write(api, "albums", "aid")
    @audited(api, "albums", "aid")
    async def update_album(aid: str, body: AlbumUpdate, user: dict = Depends(api["get_current_user"])):
        album = await api["get_tenant_doc"]("albums", aid, user)
        await db().albums.update_one({"id": aid, "customer_id": album["customer_id"]}, {"$set": {"name": body.name}})
        return {**album, "name": body.name}

    @router.post("/albums/{aid}/tracks")
    @relationship_write(api, "albums", "aid")
    @audited(api, "albums", "aid")
    async def add_album_tracks(aid: str, body: AlbumTracks, user: dict = Depends(api["get_current_user"])):
        album = await api["get_tenant_doc"]("albums", aid, user)
        await api["verify_customer_refs"]("tracks", album["customer_id"], body.track_ids, "parça")
        await db().tracks.update_many({"customer_id": album["customer_id"], "id": {"$in": body.track_ids}}, {"$set": {"album_id": aid}})
        return {"ok": True}

    @router.delete("/albums/{aid}")
    @relationship_write(api, "albums", "aid")
    @audited(api, "albums", "aid")
    async def delete_album(aid: str, user: dict = Depends(api["get_current_user"])):
        album = await api["get_tenant_doc"]("albums", aid, user)
        # Preserve existing playback on album deletion; freeze each dynamic list.
        playlists = await db().playlists.find({"customer_id": album["customer_id"], "album_ids": aid}, {"_id": 0}).to_list(None)
        for playlist in playlists:
            tracks = await resolved_tracks(api, {**playlist, "album_ids": [aid]})
            await db().playlists.update_one({"id": playlist["id"], "customer_id": album["customer_id"]}, {"$set": {
                "track_ids": [t["id"] for t in tracks], "album_ids": [a for a in playlist.get("album_ids", []) if a != aid]}})
        await db().tracks.update_many({"customer_id": album["customer_id"], "album_id": aid}, {"$unset": {"album_id": ""}})
        await db().albums.delete_one({"id": aid, "customer_id": album["customer_id"]})
        return {"ok": True}

    @router.post("/playlists/{pid}/album-selection")
    @relationship_write(api, "playlists", "pid")
    @audited(api, "playlists", "pid")
    async def select_album(pid: str, body: AlbumSelection, user: dict = Depends(api["get_current_user"])):
        playlist = await api["get_tenant_doc"]("playlists", pid, user)
        cid = playlist["customer_id"]
        await require_album(api, body.album_id, cid)
        if body.branch_id:
            branch = await db().branches.find_one({"id": body.branch_id, "customer_id": cid, "active": {"$ne": False}})
            device = await db().devices.find_one({"branch_id": body.branch_id, "customer_id": cid, "current_playlist_id": pid})
            if not branch or not device: raise HTTPException(409, "Şubenin cihazına önce bu çalma listesini atayın")
        if body.whole_album:
            update = {"$addToSet": {"album_ids": body.album_id}}
        else:
            await api["verify_customer_refs"]("tracks", cid, body.track_ids, "parça")
            if not body.track_ids or await db().tracks.count_documents({"customer_id": cid, "id": {"$in": body.track_ids}, "album_id": body.album_id}) != len(body.track_ids):
                raise HTTPException(422, "Seçilen parçalar bu albüme ait olmalı")
            update = {"$addToSet": {"track_ids": {"$each": body.track_ids}}}
        await db().playlists.update_one({"id": pid, "customer_id": cid}, update)
        return await db().playlists.find_one({"id": pid, "customer_id": cid}, {"_id": 0})

    api.update(list_albums=list_albums, create_album=create_album, update_album=update_album, delete_album=delete_album,
               add_album_tracks=add_album_tracks, select_album=select_album)
