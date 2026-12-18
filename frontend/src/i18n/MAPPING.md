# T7/F-1 i18n 抽键对照表

共 377 条键（`zh-CN.js` 与 `en.js` 键集一致）；位置为首次引用文件与行号。

| 键 | 中文 | 英文 | 文件位置 |
|---|---|---|---|
| `app.goAdmin` | 前往主持人后台 | Go to host dashboard | `App.jsx:64` |
| `app.notFoundBody` | 请检查链接是否正确，或返回主持人后台。 | Check the link, or return to the host dashboard. | `App.jsx:62` |
| `app.notFoundTitle` | 页面不存在 | Page not found | `App.jsx:61` |
| `app.redirecting` | 正在前往主持人后台… | Opening the host dashboard… | `App.jsx:46` |
| `health.reasonBoth` | 服务器缺少 ffmpeg/ffprobe 或 libx264 编码器 | The server is missing ffmpeg/ffprobe or the libx264 encoder | `components/HealthBanner.jsx:9` |
| `health.reasonFfmpeg` | 服务器缺少 ffmpeg/ffprobe | The server is missing ffmpeg/ffprobe | `components/HealthBanner.jsx:11` |
| `health.reasonX264` | 服务器缺少 libx264 编码器 | The server is missing the libx264 encoder | `components/HealthBanner.jsx:13` |
| `health.suffix` | ；照片上传与画廊正常。 | ; photo upload and the gallery remain available. | `components/HealthBanner.jsx:20` |
| `health.unavailableTitle` | 视频上传暂不可用，照片可正常上传 | Video uploads are temporarily unavailable; photos still work | `components/HealthBanner.jsx:17` |
| `common.close` | 关闭 | Close | `components/Lightbox.jsx:424` |
| `common.downloadOriginalAria` | 下载原图 | Download original | `components/Lightbox.jsx:408` |
| `common.downloadOriginalShort` | 下载原图 | Download original | `components/Lightbox.jsx:411` |
| `common.uploadedAt` | {time} 上传 | Uploaded {time} | `components/Lightbox.jsx:540` |
| `lightbox.altLive` | {uploader} 上传的实况照片 | {uploader}'s Live Photo | `components/Lightbox.jsx:497` |
| `lightbox.altPhoto` | {uploader} 上传的照片 | Photo uploaded by {uploader} | `components/Lightbox.jsx:498` |
| `lightbox.ariaLabel` | 照片详情 | Photo details | `components/Lightbox.jsx:388` |
| `lightbox.closeAria` | 关闭大图 | Close photo viewer | `components/Lightbox.jsx:423` |
| `lightbox.exitFullscreen` | 退出全屏 | Exit fullscreen | `components/Lightbox.jsx:418` |
| `lightbox.failedSub` | 可能已被主持人下架，或网络暂时中断。 | It may have been removed by the host, or the network is temporarily unavailable. | `components/Lightbox.jsx:461` |
| `lightbox.failedTitle` | 这条内容暂时无法加载 | This item can't be loaded right now | `components/Lightbox.jsx:460` |
| `lightbox.fullscreen` | 全屏 | Fullscreen | `components/Lightbox.jsx:418` |
| `lightbox.liveSuffix` |  · 实况照片 |  · Live Photo | `components/Lightbox.jsx:399` |
| `lightbox.next` | 下一张 | Next | `components/Lightbox.jsx:528` |
| `lightbox.photoUnavailable` | 图片暂不可用 | Photo is unavailable | `components/Lightbox.jsx:522` |
| `lightbox.prev` | 上一张 | Previous | `components/Lightbox.jsx:444` |
| `lightbox.privacyRaw` | 照片按原样发布 · 原文件主持人可下 | Photos published as uploaded · Original available to the host | `components/Lightbox.jsx:546` |
| `lightbox.privacyStripped` | GPS 已剥离 · 原文件主持人可下 | GPS removed · Original available to the host | `components/Lightbox.jsx:545` |
| `lightbox.replayLive` | 点按重播实况 | Tap to replay Live Photo | `components/Lightbox.jsx:517` |
| `lightbox.videoSuffix` |  · 视频预览 720p |  · Video preview 720p | `components/Lightbox.jsx:397` |
| `lightbox.videoUnavailable` | 视频预览暂不可用 | Video preview is unavailable | `components/Lightbox.jsx:479` |
| `qr.defaultLabel` | 二维码 | QR code | `components/QrCode.jsx:8` |
| `common.retry` | 重试 | Retry | `components/UploadPanel.jsx:528` |
| `upload.chunkResumeOn` | 分片续传已开启 | Chunk resume enabled | `components/UploadPanel.jsx:168` |
| `upload.closedBody` | 主持人已关闭本场活动的上传，感谢你的分享。下方画廊仍可继续浏览已上墙的照片和视频。 | The host closed uploads for this event. Thanks for sharing — you can still browse the photos and videos below. | `components/UploadPanel.jsx:349` |
| `upload.closedTitle` | 上传已截止 | Uploads are closed | `components/UploadPanel.jsx:348` |
| `upload.doneDetail` | 画廊与大屏都能看到 | Visible in the gallery and on the big screen | `components/UploadPanel.jsx:209` |
| `upload.dropPrimary` | 点击选择照片 / 视频，或拖到这里 | Click to choose photos / videos, or drop them here | `components/UploadPanel.jsx:416` |
| `upload.dropResume` | 大文件自动分片续传，断网回来接着传 | Large files resume in chunks after a dropped connection | `components/UploadPanel.jsx:418` |
| `upload.dropTypes` | 支持 JPG · PNG · HEIC · MP4 / MOV · 可多选 | JPG · PNG · HEIC · MP4 / MOV · multiple files supported | `components/UploadPanel.jsx:417` |
| `upload.emptyHint` | 还没有选择文件。第一批照片上墙后，这里会显示每个文件的上传进度。 | No files selected yet. Once the first photos are on the wall, each file's progress will appear here. | `components/UploadPanel.jsx:536` |
| `upload.failedClosed` | 上传已截止，无法继续上传 | Uploads are closed; this file can't continue | `components/UploadPanel.jsx:227` |
| `upload.failedRemoved` | 处理失败或已被主持人下架（主持人后台可查看） | Processing failed or the host removed it (visible in the host dashboard) | `components/UploadPanel.jsx:218` |
| `upload.failedRetry` | 处理失败，请重试或让主持人后台查看 | Processing failed. Retry, or ask the host to check the dashboard | `components/UploadPanel.jsx:219` |
| `upload.kindVideo` | 视频 | Video | `components/UploadPanel.jsx:483` |
| `upload.lead` | 免注册，填个昵称就能传。同时上传 2 个文件，其余自动排队；处理完成后立刻出现在画廊和大屏。 | No account needed — just add a nickname. Two files upload at once and the rest queue automatically; finished items appear in the gallery and on the big screen. | `components/UploadPanel.jsx:364` |
| `upload.networkFlaky` | 网络波动，继续查询处理进度… | Network is unstable; still checking processing status… | `components/UploadPanel.jsx:152` |
| `upload.nicknameLabel` | 你的昵称（照片和留言都用它） | Your nickname (used for photos and messages) | `components/UploadPanel.jsx:379` |
| `upload.nicknamePlaceholder` | 例如：小马 | e.g. Alex | `components/UploadPanel.jsx:386` |
| `upload.notice.sessionRestarted` | 上次上传会话已失效，已重新开始 | The previous upload session expired; started again | `components/UploadPanel.jsx:186` |
| `upload.pollQueued` | 排队处理中… | Queued for processing… | `components/UploadPanel.jsx:137` |
| `upload.processing.heic` | HEIC 转码… | Converting HEIC… | `components/UploadPanel.jsx:31` |
| `upload.processing.heicStripped` | HEIC 转码 · 剥离 GPS… | Converting HEIC · removing GPS… | `components/UploadPanel.jsx:30` |
| `upload.processing.thumbnail` | 生成缩略图… | Generating thumbnail… | `components/UploadPanel.jsx:23` |
| `upload.processing.thumbnailStripped` | 生成缩略图 · 剥离 GPS… | Generating thumbnail · removing GPS… | `components/UploadPanel.jsx:22` |
| `upload.processing.video` | 转 720p 预览… | Transcoding 720p preview… | `components/UploadPanel.jsx:26` |
| `upload.processingLabel` | 处理中 | Processing | `components/UploadPanel.jsx:494` |
| `upload.queueAria` | 上传队列 | Upload queue | `components/UploadPanel.jsx:435` |
| `upload.restarted` | 已重新开始 | Restarted | `components/UploadPanel.jsx:485` |
| `upload.retryWaiting` | 等待重试… | Waiting to retry… | `components/UploadPanel.jsx:312` |
| `upload.sectionAria` | 上传 | Upload | `components/UploadPanel.jsx:343` |
| `upload.sectionOpenAria` | 上传照片或视频 | Upload photos or videos | `components/UploadPanel.jsx:360` |
| `upload.status.done` | 已上墙 ✓ | On the wall ✓ | `components/UploadPanel.jsx:50` |
| `upload.status.failed` | 上传失败 | Upload failed | `components/UploadPanel.jsx:52` |
| `upload.status.processing` | 处理中 | Processing | `components/UploadPanel.jsx:48` |
| `upload.status.uploading` | 上传中 {progress}% | Uploading {progress}% | `components/UploadPanel.jsx:46` |
| `upload.status.waiting` | 等待上传 | Waiting to upload | `components/UploadPanel.jsx:44` |
| `upload.title` | 上传照片 / 视频 | Upload photos / videos | `components/UploadPanel.jsx:363` |
| `upload.viewInGalleryAria` | 查看 {name} 在画廊中的位置 | View {name} in the gallery | `components/UploadPanel.jsx:453` |
| `upload.viewMine` | 去画廊看我的照片 | See my photos in the gallery | `components/UploadPanel.jsx:372` |
| `upload.viewMineShort` | 看我的照片 | View my photos | `components/UploadPanel.jsx:515` |
| `language.en` | EN | EN | `i18n/index.jsx:102` |
| `language.label` | 选择语言 | Language | `i18n/index.jsx:86` |
| `language.zh` | 中文 | 中文 | `i18n/index.jsx:94` |
| `admin.allEvents` | 全部活动 | All events | `pages/AdminPage.jsx:236` |
| `admin.archive` | 归档活动 | Archive event | `pages/AdminPage.jsx:1094` |
| `admin.archiveDone` | 已归档活动，上传与留言已关闭；已有内容仍可浏览 | Event archived. Uploads and messages are closed; existing content remains readable. | `pages/AdminPage.jsx:796` |
| `admin.archiveOff` | 归档后活动转为只读：关闭上传与留言，已有内容仍可浏览；随时可取消归档。 | Archiving makes the event read-only: uploads and messages close, existing content stays readable, and you can unarchive anytime. | `pages/AdminPage.jsx:1086` |
| `admin.archiveOn` | 已归档：活动只读，上传与留言入口关闭；取消归档后恢复可写。 | Archived: the event is read-only; uploads and messages are closed. Unarchive to make it writable again. | `pages/AdminPage.jsx:1086` |
| `admin.archiveSwitchTitle` | 归档活动 | Archive event | `pages/AdminPage.jsx:1084` |
| `admin.archived` | 已归档 | Archived | `pages/AdminPage.jsx:293` |
| `admin.archivedBannerBody` | 上传与留言已关闭，已有画廊、留言与大屏保持可读；取消归档可恢复可写状态。 | Uploads and messages are closed. The gallery, messages and big screen remain readable; unarchive to make the event writable again. | `pages/AdminPage.jsx:1030` |
| `admin.archivedBannerTitle` | 活动已归档 | Event archived | `pages/AdminPage.jsx:1029` |
| `admin.backListAria` | 返回活动列表 | Back to events | `pages/AdminPage.jsx:1559` |
| `admin.backToList` | 返回活动列表 | Back to events | `pages/AdminPage.jsx:927` |
| `admin.backToListShort` | ← 活动列表 | ← Events | `pages/AdminPage.jsx:966` |
| `admin.busy` | 处理中… | Working… | `pages/AdminPage.jsx:415` |
| `admin.closeUpload` | 关闭上传 | Close uploads | `pages/AdminPage.jsx:328` |
| `admin.connectErrorTitle` | 后台暂时无法连接 | The dashboard can't connect | `pages/AdminPage.jsx:1538` |
| `admin.copyEventLink` | 复制活动链接 | Copy event link | `pages/AdminPage.jsx:1121` |
| `admin.copyFailed` | 复制失败，请手动复制链接 | Copy failed. Please copy the link manually | `pages/AdminPage.jsx:781` |
| `admin.create` | 创建活动 | Create event | `pages/AdminPage.jsx:227` |
| `admin.creating` | 创建中… | Creating… | `pages/AdminPage.jsx:227` |
| `admin.deleteUploadAria` | 删除 {name} 的上传 | Delete upload from {name} | `pages/AdminPage.jsx:487` |
| `admin.deletedUpload` | 已下架 {name} 的{kind} | Removed {name}'s {kind} | `pages/AdminPage.jsx:860` |
| `admin.detailArchivedLead` | 活动已归档，上传与留言已关闭；画廊、留言与大屏仍可只读浏览。 | This event is archived. Uploads and messages are closed; the gallery, messages and big screen remain readable. | `pages/AdminPage.jsx:987` |
| `admin.detailClosed` | 上传已关闭 | Uploads closed | `pages/AdminPage.jsx:977` |
| `admin.detailClosedLead` | 上传已截止，宾客仍可浏览画廊；随时可以重新开放上传。 | Uploads are closed, but guests can still browse the gallery. You can reopen uploads anytime. | `pages/AdminPage.jsx:990` |
| `admin.detailOpen` | 上传开放中 | Uploads open | `pages/AdminPage.jsx:977` |
| `admin.detailOpenLead` | 宾客扫描二维码即可免注册上传；上传处理完成后立刻出现在画廊与大屏。 | Guests can scan the QR code to upload without an account; finished items appear in the gallery and on the big screen immediately. | `pages/AdminPage.jsx:989` |
| `admin.enter` | 进入后台 | Open dashboard | `pages/AdminPage.jsx:97` |
| `admin.eventCount` | {count} 场 | {count} event(s) | `pages/AdminPage.jsx:237` |
| `admin.eventCreated` | 活动已创建 | Event created | `pages/AdminPage.jsx:1446` |
| `admin.eventId` | 活动 ID： | Event ID:  | `pages/AdminPage.jsx:1125` |
| `admin.eventsLead` | 创建活动、打开二维码，让宾客扫码上传；每场活动独立保存。 | Create an event, show its QR code, and let guests scan to upload. Every event is stored separately. | `pages/AdminPage.jsx:170` |
| `admin.eventsTitle` | 活动 | Events | `pages/AdminPage.jsx:169` |
| `admin.exportZip` | 打包下载 | Download ZIP | `pages/AdminPage.jsx:1017` |
| `admin.failedBannerBody` | 失败文件不会出现在画廊，也不会对外提供媒体；原文件已保留，可重试或下载原文件离线处理。 | Failed files never appear in the gallery or served media. Originals are kept so you can retry or download them for offline handling. | `pages/AdminPage.jsx:1154` |
| `admin.failedBannerTitle` | {count} 个上传处理失败 | {count} upload(s) failed | `pages/AdminPage.jsx:1153` |
| `admin.failedCount` | {count} 失败 | {count} failed | `pages/AdminPage.jsx:298` |
| `admin.feature` | 设为精选 | Feature | `pages/AdminPage.jsx:439` |
| `admin.featuredDone` | 已设为精选 | Marked as featured | `pages/AdminPage.jsx:815` |
| `admin.lastUpload` | 最近上传：{time} | Last upload: {time} | `pages/AdminPage.jsx:284` |
| `admin.linkCopied` | 活动链接已复制 | Event link copied | `pages/AdminPage.jsx:1046` |
| `admin.loadingAuth` | 正在确认登录状态… | Checking sign-in status… | `pages/AdminPage.jsx:1511` |
| `admin.loadingDetail` | 正在加载活动详情… | Loading event details… | `pages/AdminPage.jsx:912` |
| `admin.loadingEvents` | 正在加载活动… | Loading events… | `pages/AdminPage.jsx:242` |
| `admin.loadingMessages` | 正在加载留言… | Loading messages… | `pages/AdminPage.jsx:641` |
| `admin.loadingUploads` | 正在加载上传列表… | Loading uploads… | `pages/AdminPage.jsx:1188` |
| `admin.loggedOut` | 已退出登录 | Signed out | `pages/AdminPage.jsx:1432` |
| `admin.loginLead` | 管理活动、二维码与上传。输入服务端配置的主持人口令进入后台。 | Manage events, QR codes and uploads. Enter the host password configured on the server. | `pages/AdminPage.jsx:72` |
| `admin.loginRequired` | 请输入主持人密码 | Enter the host password | `pages/AdminPage.jsx:1397` |
| `admin.loginSuccess` | 登录成功 | Signed in | `pages/AdminPage.jsx:1407` |
| `admin.loginTitle` | 主持人登录 | Host sign in | `pages/AdminPage.jsx:71` |
| `admin.logout` | 退出登录 | Sign out | `pages/AdminPage.jsx:1585` |
| `admin.managePhotosLead` | 删除后立即从画廊与大屏下架，可在提示条中撤销恢复；处理失败可重试或下载原文件。 | Deleting removes an item from the gallery and big screen immediately; use the toast to undo. Failed uploads can be retried or downloaded as originals. | `pages/AdminPage.jsx:1134` |
| `admin.managePhotosTitle` | 管理照片 | Manage photos | `pages/AdminPage.jsx:1132` |
| `admin.messageDeleted` | 已删除留言 | Message deleted | `pages/AdminPage.jsx:579` |
| `admin.messageRestored` | 已恢复留言 | Message restored | `pages/AdminPage.jsx:586` |
| `admin.messagesLead` | 留言直接上墙、不事前审核；删除后立即从宾客画廊与大屏隐藏，可随时恢复。 | Messages appear instantly without pre-moderation. Deleting hides them from the guest gallery and big screen immediately, and they can be restored anytime. | `pages/AdminPage.jsx:618` |
| `admin.messagesShort` | 留言 | Messages | `pages/AdminPage.jsx:281` |
| `admin.messagesTitle` | 留言管理 | Message moderation | `pages/AdminPage.jsx:617` |
| `admin.nameLabel` | 活动名称 | Event name | `pages/AdminPage.jsx:189` |
| `admin.namePlaceholder` | 例如：冬夜小聚 | e.g. Winter Gathering | `pages/AdminPage.jsx:196` |
| `admin.navAria` | 主持台导航 | Host dashboard navigation | `pages/AdminPage.jsx:1562` |
| `admin.navEvents` | 活动 | Events | `pages/AdminPage.jsx:1567` |
| `admin.navMessages` | 留言墙 | Message wall | `pages/AdminPage.jsx:1573` |
| `admin.navMessagesDisabled` | 留言墙将在 T4 开放 | Message wall will be available in T4 | `pages/AdminPage.jsx:1571` |
| `admin.newEvent` | 新建活动 | New event | `pages/AdminPage.jsx:175` |
| `admin.newEventLead` | 创建后会立即进入活动详情页，可展示二维码并开始收集照片。 | After creating, you'll go straight to the event page to show the QR code and start collecting photos. | `pages/AdminPage.jsx:186` |
| `admin.newEventTitle` | 新建活动 | Create event | `pages/AdminPage.jsx:185` |
| `admin.noEventsBody` | 在上方填写活动名称，创建第一场聚会吧。 | Enter an event name above to create the first gathering. | `pages/AdminPage.jsx:342` |
| `admin.noEventsTitle` | 还没有活动 | No events yet | `pages/AdminPage.jsx:341` |
| `admin.noMessagesBody` | 宾客发送的留言会显示在这里。 | Messages from guests will appear here. | `pages/AdminPage.jsx:717` |
| `admin.noMessagesTitle` | 还没有留言 | No messages yet | `pages/AdminPage.jsx:716` |
| `admin.noUploadsBody` | 把宾客页二维码发给朋友，上传成功后会显示在这里。 | Send the guest page QR code to friends; successful uploads will appear here. | `pages/AdminPage.jsx:1219` |
| `admin.noUploadsTitle` | 还没有上传 | No uploads yet | `pages/AdminPage.jsx:1218` |
| `admin.off` | 关闭 | Off | `pages/AdminPage.jsx:1111` |
| `admin.on` | 开启 | On | `pages/AdminPage.jsx:1111` |
| `admin.onWall` | 已上墙 | On the wall | `pages/AdminPage.jsx:676` |
| `admin.openGuest` | 打开宾客页 | Open guest page | `pages/AdminPage.jsx:1000` |
| `admin.openScreen` | 打开大屏 | Open big screen | `pages/AdminPage.jsx:1009` |
| `admin.openUpload` | 开放上传 | Open uploads | `pages/AdminPage.jsx:328` |
| `admin.passcodeLabel` | 宾客口令（可选） | Guest passcode (optional) | `pages/AdminPage.jsx:201` |
| `admin.passcodePlaceholder` | 留空表示扫码直进，无需口令 | Leave blank for open access without a passcode | `pages/AdminPage.jsx:208` |
| `admin.passcodeShort` | 口令 | Passcode | `pages/AdminPage.jsx:305` |
| `admin.passwordLabel` | 主持人密码 | Host password | `pages/AdminPage.jsx:84` |
| `admin.passwordPlaceholder` | 请输入 ADMIN_PASSWORD | Enter ADMIN_PASSWORD | `pages/AdminPage.jsx:90` |
| `admin.processingCount` | {count} 个处理中 | {count} processing | `pages/AdminPage.jsx:1144` |
| `admin.publishedSummary` | 共 {count} 条已发布内容 | {count} published item(s) | `pages/AdminPage.jsx:1135` |
| `admin.qrLabel` | {label}活动二维码 | {label} event QR code | `pages/AdminPage.jsx:1040` |
| `admin.qrLead` | 宾客扫这个码即可进入活动上传；二维码按当前页面地址生成。 | Guests scan this code to join and upload. It is generated from the current page URL. | `pages/AdminPage.jsx:1037` |
| `admin.qrTitle` | 邀请二维码 | Invite QR code | `pages/AdminPage.jsx:1036` |
| `admin.recordCount` | {count} 条记录 | {count} records | `pages/AdminPage.jsx:1147` |
| `admin.refresh` | 刷新 | Refresh | `pages/AdminPage.jsx:179` |
| `admin.removed` | 已下架 | Removed | `pages/AdminPage.jsx:395` |
| `admin.restoreMessage` | 恢复留言 | Restore message | `pages/AdminPage.jsx:693` |
| `admin.restoreToWall` | 恢复上墙 | Restore to wall | `pages/AdminPage.jsx:402` |
| `admin.restoredWall` | 已恢复上墙 | Restored to the wall | `pages/AdminPage.jsx:867` |
| `admin.restoring` | 恢复中… | Restoring… | `pages/AdminPage.jsx:402` |
| `admin.retried` | 已重新加入处理队列 | Re-queued for processing | `pages/AdminPage.jsx:900` |
| `admin.settingsLead` | 改动即时生效，不需要重启服务。 | Changes apply instantly; no server restart needed. | `pages/AdminPage.jsx:1057` |
| `admin.settingsTitle` | 活动设置 | Event settings | `pages/AdminPage.jsx:1056` |
| `admin.setupAfter` |  设置一个足够长的随机口令并重启服务；宾客上传页不受影响。 |  to configure a long random password and restart the service; guest uploads are unaffected. | `pages/AdminPage.jsx:122` |
| `admin.setupBefore` | 服务端尚未设置  | The server hasn't set the  | `pages/AdminPage.jsx:118` |
| `admin.setupMiddle` |  环境变量。请参照  |  environment variable yet. See  | `pages/AdminPage.jsx:120` |
| `admin.setupTitle` | 需要配置主持人密码 | Host password required | `pages/AdminPage.jsx:116` |
| `admin.statFailed` | 失败数 | Failed | `pages/AdminPage.jsx:1173` |
| `admin.statMessages` | 留言数 | Messages | `pages/AdminPage.jsx:1181` |
| `admin.statPhotos` | 照片 | Photos | `pages/AdminPage.jsx:275` |
| `admin.statStorage` | 存储占用 | Storage used | `pages/AdminPage.jsx:1177` |
| `admin.statUploaders` | 上传人数 | Uploaders | `pages/AdminPage.jsx:1161` |
| `admin.statVideos` | 视频 | Videos | `pages/AdminPage.jsx:278` |
| `admin.stateReadonly` | 只读 | Read-only | `pages/AdminPage.jsx:310` |
| `admin.statementEnd` | 。 | . | `pages/AdminPage.jsx:1137` |
| `admin.statusActive` | 正常 | Active | `pages/AdminPage.jsx:623` |
| `admin.statusAll` | 全部 | All | `pages/AdminPage.jsx:622` |
| `admin.statusDeleted` | 已删除 | Deleted | `pages/AdminPage.jsx:624` |
| `admin.stripImmutable` | 创建后不可更改。 | Can't be changed after creation. | `pages/AdminPage.jsx:223` |
| `admin.stripLabel` | 剥离照片 GPS 与设备元数据 | Remove photo GPS and device metadata | `pages/AdminPage.jsx:213` |
| `admin.stripOnDefault` | 开启（默认） | On (default) | `pages/AdminPage.jsx:221` |
| `admin.strippingImmutableSuffix` | （创建后不可更改） |  (can't be changed after creation) | `pages/AdminPage.jsx:1107` |
| `admin.strippingOff` | 已关闭：照片按原样发布。 | Off: photos are published as uploaded. | `pages/AdminPage.jsx:1106` |
| `admin.strippingOn` | 已开启：发布前剥离 GPS 与设备元数据。 | On: GPS and device metadata are removed before publishing. | `pages/AdminPage.jsx:1106` |
| `admin.strippingTitle` | 照片元数据剥离 | Photo metadata removal | `pages/AdminPage.jsx:1104` |
| `admin.switchArchived` | 活动已归档，上传相关操作已禁用；取消归档后可恢复原上传开关状态。 | The event is archived and upload controls are disabled. Unarchive it to restore the previous upload switch state. | `pages/AdminPage.jsx:1063` |
| `admin.switchClosed` | 当前已关闭上传；重新开启后宾客可继续扫码上传。 | Uploads are currently closed. Reopen to let guests scan and upload again. | `pages/AdminPage.jsx:1066` |
| `admin.switchOpen` | 当前宾客可以继续上传；关闭后活动转为只读，进行中的分片会话会中止。 | Guests can upload now. Closing makes the event read-only and aborts active chunk sessions. | `pages/AdminPage.jsx:1065` |
| `admin.toggleCloseAria` | 关闭 {name} 的上传 | Close uploads for {name} | `pages/AdminPage.jsx:321` |
| `admin.toggleOpenAria` | 开放 {name} 的上传 | Open uploads for {name} | `pages/AdminPage.jsx:322` |
| `admin.unarchive` | 取消归档 | Unarchive | `pages/AdminPage.jsx:1094` |
| `admin.unarchiveDone` | 已取消归档，活动恢复可写 | Event unarchived. It is writable again. | `pages/AdminPage.jsx:797` |
| `admin.undo` | 撤销 | Undo | `pages/AdminPage.jsx:580` |
| `admin.unfeature` | 取消精选 | Unfeature | `pages/AdminPage.jsx:439` |
| `admin.unfeaturedDone` | 已取消精选 | Removed from featured | `pages/AdminPage.jsx:815` |
| `admin.uploadClosed` | 已关闭 | Closed | `pages/AdminPage.jsx:313` |
| `admin.uploadKindPhoto` | 照片 | photo | `pages/AdminPage.jsx:859` |
| `admin.uploadOpen` | 上传开放 | Uploads open | `pages/AdminPage.jsx:312` |
| `admin.uploadSwitchTitle` | 开放上传 | Open uploads | `pages/AdminPage.jsx:1060` |
| `admin.uploadsClosed` | 已关闭上传，进行中的分片会话已中止 | Uploads closed; active chunk sessions were aborted | `pages/AdminPage.jsx:832` |
| `admin.uploadsClosedFor` | 已关闭 {name} 的上传，进行中的分片会话已中止 | Uploads closed for {name}; active chunk sessions were aborted | `pages/AdminPage.jsx:1480` |
| `admin.uploadsOpened` | 已开放上传，宾客可以继续上传 | Uploads opened; guests can upload again | `pages/AdminPage.jsx:831` |
| `admin.uploadsOpenedFor` | 已开放 {name} 的上传 | Uploads opened for {name} | `pages/AdminPage.jsx:1479` |
| `admin.waitingProcess` | 等待处理 | Queued | `pages/AdminPage.jsx:428` |
| `admin.withVideos` | （含 {count} 段视频） |  ({count} video(s)) | `pages/AdminPage.jsx:1136` |
| `app.adminFooter` | 主持人后台 · 改动即时生效 · 原文件仅在这里可下载 | Host dashboard · changes apply instantly · originals are downloadable only here | `pages/AdminPage.jsx:1629` |
| `app.adminTag` | 主持人后台 | Host | `pages/AdminPage.jsx:66` |
| `app.guestFooterBrand` | 追 忆 · A F T E R G L O W | 追 忆 · A F T E R G L O W | `pages/AdminPage.jsx:1628` |
| `common.copyLink` | 复制链接 | Copy link | `pages/AdminPage.jsx:1049` |
| `common.delete` | 删除 | Delete | `pages/AdminPage.jsx:488` |
| `common.downloadOriginal` | 下载原文件 | Download original | `pages/AdminPage.jsx:419` |
| `common.preview` | 预览 | Preview | `pages/AdminPage.jsx:459` |
| `common.reload` | 重新加载 | Reload | `pages/AdminPage.jsx:652` |
| `errors.invalid_password` | 口令不正确，请重试 | Incorrect password. Please try again. | `pages/AdminPage.jsx:1411` |
| `errors.unauthorized` | 登录已失效，请重新登录 | Your session expired. Please sign in again. | `pages/AdminPage.jsx:518` |
| `guest.eventNotFound` | 活动不存在 | Event not found | `pages/AdminPage.jsx:1361` |
| `guest.passcodeProtected` | 口令保护 | Passcode protected | `pages/AdminPage.jsx:981` |
| `guest.verifying` | 验证中… | Checking… | `pages/AdminPage.jsx:97` |
| `app.guestTag` | 宾客入口 | Guest | `pages/GuestPage.jsx:910` |
| `app.screenTag` | 大屏轮播 | Slideshow | `pages/GuestPage.jsx:945` |
| `common.backHome` | 返回首页 | Back to home | `pages/GuestPage.jsx:881` |
| `guest.allPeople` | 所有人 | Everyone | `pages/GuestPage.jsx:1202` |
| `guest.altVideoPoster` | {name} 上传的视频封面 | Video poster uploaded by {name} | `pages/GuestPage.jsx:1351` |
| `guest.archivedSub` | 活动已归档，照片与留言仍可继续浏览 | This event is archived. Photos and messages are still available to browse. | `pages/GuestPage.jsx:997` |
| `guest.autoWall` | 就绪后自动上墙 | Appears automatically when ready | `pages/GuestPage.jsx:1284` |
| `guest.byFriend` | 按朋友看： | By friend: | `pages/GuestPage.jsx:1196` |
| `guest.canReupload` | 可重新上传 | You can upload again | `pages/GuestPage.jsx:1284` |
| `guest.closeFailedPlaceholder` | 关闭失败占位 | Dismiss failed item | `pages/GuestPage.jsx:1275` |
| `guest.closedSub` | 感谢参与，今晚的照片和视频都在这里 | Thanks for joining. Tonight's photos and videos are all here. | `pages/GuestPage.jsx:1000` |
| `guest.composingAs` | 以「{name}」留言 | Posting as “{name}” | `pages/GuestPage.jsx:1094` |
| `guest.copyFailed` | 复制失败，请手动复制地址栏链接 | Copy failed. Please copy the address bar link manually | `pages/GuestPage.jsx:626` |
| `guest.edit` | 修改 | Edit | `pages/GuestPage.jsx:1096` |
| `guest.emptyClosedBody` | 本次活动还没有可展示的照片，感谢参与。 | No photos to show for this event yet. Thanks for joining. | `pages/GuestPage.jsx:1421` |
| `guest.emptyFilter` | 这个筛选下还没有内容。 | Nothing matches this filter yet. | `pages/GuestPage.jsx:1400` |
| `guest.emptyOpenBody` | 选几张现场的照片或视频，处理完成后会立刻出现在这里。 | Choose photos or videos from the event; they'll appear here as soon as processing finishes. | `pages/GuestPage.jsx:1421` |
| `guest.emptyTitle` | 第一张照片还在路上 | The first photo is on its way | `pages/GuestPage.jsx:1419` |
| `guest.endedNotice` | 活动已结束 · 留言入口已关闭，照片与留言仍可浏览 | Event ended · Messages are closed, but photos and messages remain available. | `pages/GuestPage.jsx:1144` |
| `guest.enterEvent` | 进入活动 | Enter event | `pages/GuestPage.jsx:65` |
| `guest.eventEnded` | 活动已结束 | This event has ended | `pages/GuestPage.jsx:544` |
| `guest.featured` | 精选 | Featured | `pages/GuestPage.jsx:1364` |
| `guest.filterAll` | 全部 | All | `pages/GuestPage.jsx:1158` |
| `guest.filterFeatured` | 只看精选 | Featured only | `pages/GuestPage.jsx:1189` |
| `guest.filterPhoto` | 照片 | Photos | `pages/GuestPage.jsx:1168` |
| `guest.filterVideo` | 视频 | Videos | `pages/GuestPage.jsx:1178` |
| `guest.galleryLead` | 每张照片与大屏同步上墙，留言也在这里直接上墙；点击可看大图或播放视频预览。 | Every photo joins the big screen live, and messages appear here too. Click any item for a larger view or video preview. | `pages/GuestPage.jsx:1074` |
| `guest.galleryLoadFailed` | 画廊加载失败 | Failed to load the gallery | `pages/GuestPage.jsx:1238` |
| `guest.galleryPasscodeChanged` | 活动可能已更换口令，请刷新页面重新解锁。 | The event passcode may have changed. Refresh and unlock again. | `pages/GuestPage.jsx:191` |
| `guest.galleryTitle` | 活动画廊 | Event gallery | `pages/GuestPage.jsx:1072` |
| `guest.gateBody` | 这是一场口令保护的活动，输入口令后即可上传和浏览照片墙。 | This event is passcode protected. Enter the passcode to upload and browse the photo wall. | `pages/GuestPage.jsx:50` |
| `guest.homeAria` | 追忆 Afterglow 活动首页 | Afterglow event home | `pages/GuestPage.jsx:934` |
| `guest.justPosted` | 刚刚上墙 | Just posted | `pages/GuestPage.jsx:1371` |
| `guest.linkCopied` | 活动链接已复制，发给朋友一起上墙吧 | Event link copied — send it to friends to join the wall | `pages/GuestPage.jsx:623` |
| `guest.linkCopiedPasscode` | 活动链接已复制（口令请单独告知朋友） | Event link copied (share the passcode separately) | `pages/GuestPage.jsx:622` |
| `guest.live` | 实况 | Live | `pages/GuestPage.jsx:1367` |
| `guest.loadErrorTitle` | 暂时无法打开活动 | Can't open the event right now | `pages/GuestPage.jsx:895` |
| `guest.loading` | 正在打开活动… | Opening the event… | `pages/GuestPage.jsx:865` |
| `guest.loadingGallery` | 正在加载画廊… | Loading gallery… | `pages/GuestPage.jsx:1234` |
| `guest.messageEmpty` | 留言不能为空 | Message can't be empty | `pages/GuestPage.jsx:502` |
| `guest.messageLabel` | 写一句留言 | Write a message | `pages/GuestPage.jsx:1116` |
| `guest.messagePlaceholder` | 想对大家说的话…（1–500 字） | Say something to everyone… (1–500 characters) | `pages/GuestPage.jsx:1127` |
| `guest.messagePlaceholderClosed` | 上传已截止，留言暂不可发送 | Uploads are closed; messages can't be sent right now | `pages/GuestPage.jsx:1127` |
| `guest.messagePosted` | 留言已上墙 | Message is on the wall | `pages/GuestPage.jsx:540` |
| `guest.messageTooLong` | 留言不能超过 500 字 | Message can't exceed 500 characters | `pages/GuestPage.jsx:506` |
| `guest.messageWallNote` | 直接上墙 · 主持人事后可整理 | Posts appear instantly · The host can tidy up later | `pages/GuestPage.jsx:1090` |
| `guest.messageWallTitle` | 留言墙 | Message wall | `pages/GuestPage.jsx:1089` |
| `guest.newPhotosFloat` | 有新照片 · {count} 张 · 回到顶部查看 | {count} new photo(s) · Back to top to view | `pages/GuestPage.jsx:1449` |
| `guest.notFoundBody` | 这个活动链接可能已失效，请向主持人确认二维码或链接。 | This event link may no longer be valid. Check the QR code or link with the host. | `pages/GuestPage.jsx:879` |
| `guest.openSub` | 现场的照片和视频都在这里，上传后立刻上墙 | Photos and videos from the event are all here, live on the wall right after upload. | `pages/GuestPage.jsx:999` |
| `guest.passcodeLabel` | 活动口令 | Event passcode | `pages/GuestPage.jsx:52` |
| `guest.passcodePlaceholder` | 请输入主持人分享的口令 | Enter the passcode shared by the host | `pages/GuestPage.jsx:58` |
| `guest.passcodeRequired` | 请输入活动口令 | Enter the event passcode | `pages/GuestPage.jsx:559` |
| `guest.pendingFailed` | 处理失败 | Processing failed | `pages/GuestPage.jsx:1269` |
| `guest.pendingProcessingAlt` | 上传处理中 | Upload processing | `pages/GuestPage.jsx:1262` |
| `guest.pendingUploading` | 上传处理中… | Uploading… | `pages/GuestPage.jsx:1269` |
| `guest.privacyChipRaw` | 照片按原样发布 | Photos published as uploaded | `pages/GuestPage.jsx:1082` |
| `guest.privacyChipStripped` | 隐私默认剥离 | Privacy by default | `pages/GuestPage.jsx:1082` |
| `guest.privacyFooterRaw` | 自托管 · 照片按原样发布 · 原文件仅主持人可下载 | Self-hosted · Photos published as uploaded · Originals are downloadable only by the host | `pages/GuestPage.jsx:1439` |
| `guest.privacyFooterStripped` | 自托管 · 照片发布前自动剥离 GPS 与设备元数据 · 原文件仅主持人可下载 | Self-hosted · GPS and device metadata removed before publishing · Originals are downloadable only by the host | `pages/GuestPage.jsx:1438` |
| `guest.privacyRawNote` | 照片按上传原样发布。 | Photos are published as uploaded. | `pages/GuestPage.jsx:1077` |
| `guest.privacyStrippedNote` | 我们已在发布前剥离 GPS 与设备元数据。 | GPS and device metadata are removed before publishing. | `pages/GuestPage.jsx:1076` |
| `guest.searchPlaceholder` | 输入昵称筛选… | Filter by nickname… | `pages/GuestPage.jsx:1225` |
| `guest.searchUploader` | 搜索上传者 | Search uploaders | `pages/GuestPage.jsx:1219` |
| `guest.send` | 发送留言 | Send message | `pages/GuestPage.jsx:1135` |
| `guest.sending` | 发送中… | Sending… | `pages/GuestPage.jsx:1135` |
| `guest.statMessages` | 条留言 | messages | `pages/GuestPage.jsx:1028` |
| `guest.statPhotos` | 照片 | Photos | `pages/GuestPage.jsx:1015` |
| `guest.statUploaders` | 位朋友已上传 | friends contributed | `pages/GuestPage.jsx:1023` |
| `guest.statVideos` | 视频 | Videos | `pages/GuestPage.jsx:1019` |
| `guest.statusArchived` | 活动已结束 · 仍可浏览 | Event ended · Still readable | `pages/GuestPage.jsx:978` |
| `guest.statusClosed` | 上传已截止 · 画廊仍可浏览 | Uploads closed · Gallery still open | `pages/GuestPage.jsx:980` |
| `guest.statusLive` | 正在上墙 · 新照片实时出现 | Live on the wall · New photos appear instantly | `pages/GuestPage.jsx:983` |
| `guest.statusReconnect` | 实时更新暂时中断 · 正在重连… | Live updates interrupted · Reconnecting… | `pages/GuestPage.jsx:982` |
| `guest.uploadCta` | 上传我的照片 | Upload my photos | `pages/GuestPage.jsx:1005` |
| `guest.uploadFirst` | 去上传第一张 | Upload the first one | `pages/GuestPage.jsx:1426` |
| `guest.viewAll` | 查看全部 | View all | `pages/GuestPage.jsx:1411` |
| `guest.viewScreenCta` | 看大屏轮播 | View slideshow | `pages/GuestPage.jsx:1009` |
| `guest.viewUploaderPhoto` | 查看 {name} 的照片 | View {name}'s photo | `pages/GuestPage.jsx:1333` |
| `guest.viewUploaderVideo` | 查看 {name} 的视频 | View {name}'s video | `pages/GuestPage.jsx:1332` |
| `screen.danmakuOff` | 弹幕 关 | Danmaku Off | `pages/GuestPage.jsx:991` |
| `screen.danmakuOn` | 弹幕 开 | Danmaku On | `pages/GuestPage.jsx:991` |
| `common.backToEvent` | 返回活动页 | Back to event | `pages/ScreenPage.jsx:587` |
| `common.untitledEvent` | 活动 | Event | `pages/ScreenPage.jsx:578` |
| `screen.ariaLabel` | 大屏轮播 | Slideshow | `pages/ScreenPage.jsx:673` |
| `screen.back` | 返回 | Back | `pages/ScreenPage.jsx:845` |
| `screen.connectErrorFallback` | 请检查网络后重试 | Check your network and try again | `pages/ScreenPage.jsx:617` |
| `screen.connectErrorTitle` | 大屏暂时无法连接 | The big screen can't connect | `pages/ScreenPage.jsx:616` |
| `screen.hideUi` | 隐藏界面 | Hide controls | `pages/ScreenPage.jsx:876` |
| `screen.hint` | 空格 暂停 · 方向键 切换 · H 隐藏 · F 全屏 | Space: pause · Arrows: switch · H: hide · F: fullscreen | `pages/ScreenPage.jsx:891` |
| `screen.loading` | 正在点亮大屏… | Lighting up the big screen… | `pages/ScreenPage.jsx:558` |
| `screen.lockedBadge` | 口令保护 · 大屏等待解锁 | Passcode protected · Waiting to unlock | `pages/ScreenPage.jsx:576` |
| `screen.newPhoto` | 新照片上墙 | New photo on the wall | `pages/ScreenPage.jsx:807` |
| `screen.next` | 下一张 | Next | `pages/ScreenPage.jsx:860` |
| `screen.notFoundBody` | 请确认活动二维码或链接是否正确。 | Check the event QR code or link. | `pages/ScreenPage.jsx:601` |
| `screen.notFoundTitle` | 活动不存在 | Event not found | `pages/ScreenPage.jsx:600` |
| `screen.offline` | 连接中断，正在自动重连… | Connection lost. Reconnecting… | `pages/ScreenPage.jsx:817` |
| `screen.pause` | 暂停 | Pause | `pages/ScreenPage.jsx:854` |
| `screen.pauseSlideshow` | 暂停轮播 | Pause slideshow | `pages/ScreenPage.jsx:851` |
| `screen.pausedBadge` | 已暂停 | Paused | `pages/ScreenPage.jsx:812` |
| `screen.photoLoading` | 照片加载中… | Loading photo… | `pages/ScreenPage.jsx:746` |
| `screen.prev` | 上一张 | Previous | `pages/ScreenPage.jsx:856` |
| `screen.qrCaption` | {label} · 扫码上传 | {label} · Scan to upload | `pages/ScreenPage.jsx:799` |
| `screen.resume` | 继续 | Resume | `pages/ScreenPage.jsx:854` |
| `screen.resumeSlideshow` | 继续轮播 | Resume slideshow | `pages/ScreenPage.jsx:851` |
| `screen.scanUnlock` | 扫码解锁 · {label} | Scan to unlock · {label} | `pages/ScreenPage.jsx:583` |
| `screen.scanUpload` | 扫码上传 · {label} | Scan to upload · {label} | `pages/ScreenPage.jsx:780` |
| `screen.subtitle` | AFTERGLOW · 扫码一起上墙 | AFTERGLOW · Scan to join the wall | `pages/ScreenPage.jsx:793` |
| `screen.unlockQrLabel` | {label}解锁二维码 | {label} unlock QR code | `pages/ScreenPage.jsx:582` |
| `screen.unlockTitle` | 请先扫码解锁 | Scan to unlock first | `pages/ScreenPage.jsx:579` |
| `screen.uploadQrLabel` | {label}扫码上传二维码 | {label} upload QR code | `pages/ScreenPage.jsx:779` |
| `screen.waitingBadge` | 等待第一张照片 | Waiting for the first photo | `pages/ScreenPage.jsx:772` |
| `screen.waitingSub` | 扫码上传照片，一起点亮今晚的大屏 | Scan to upload photos and light up the big screen | `pages/ScreenPage.jsx:776` |
| `screen.waitingTitle` | 扫码上传第一张照片 | Scan to upload the first photo | `pages/ScreenPage.jsx:775` |
| `upload.notice.missingChunks` | 发现分片缺失，正在自动补齐… | Missing chunks detected; filling them in automatically… | `upload.js:315` |
| `upload.notice.networkRetry` | 网络波动，自动重试提交（第 {attempt}/{max} 次）… | Network is unstable; retrying submit ({attempt}/{max})… | `upload.js:258` |
| `upload.notice.restored` | 已恢复上次上传，继续传输剩余分片… | Restored the previous upload; sending the remaining chunks… | `upload.js:355` |
| `upload.notice.retriesExhausted` | 连接中断，已自动重试多次，上传未完成 | Connection lost after several retries. Upload not completed | `upload.js:242` |
| `upload.notice.retryChunk` | 连接中断，已自动重试分片 {index}（第 {attempt}/{max} 次）… | Connection lost. Retrying chunk {index} ({attempt}/{max})… | `upload.js:215` |
| `upload.notice.stalled` | 连接中断，正在自动重试 | Connection lost. Retrying automatically | `upload.js:107` |
| `errors.admin_unconfigured` | 未配置主持人密码（ADMIN_PASSWORD） | Host password (ADMIN_PASSWORD) is not configured. | `utils.js:210` |
| `errors.chunks_missing` | 上传分片不完整，请重试 | Upload chunks are incomplete. Please try again. | `utils.js:201` |
| `errors.empty_file` | 文件是空的 | This file is empty. | `utils.js:199` |
| `errors.event_closed` | 活动已结束，当前不可上传或发留言 | This event is closed for uploads and messages. | `utils.js:195` |
| `errors.ffmpeg_unavailable` | 服务器视频处理组件不可用，暂时无法上传视频 | Video processing is unavailable on the server. Video uploads are temporarily disabled. | `utils.js:204` |
| `errors.file_too_large` | 文件超过大小上限 | This file exceeds the size limit. | `utils.js:197` |
| `errors.generic` | 操作失败，请重试 | Something went wrong. Please try again. | `utils.js:217` |
| `errors.invalid_name` | 请填写活动名称 | Enter an event name. | `utils.js:206` |
| `errors.invalid_passcode` | 活动口令不正确，请重试 | Incorrect event passcode. Please try again. | `utils.js:191` |
| `errors.invalid_state` | 当前状态无法执行此操作 | This action is not available in the current state. | `utils.js:207` |
| `errors.network_error` | 网络连接失败，请检查网络后重试 | Connection failed. Check your network and try again. | `utils.js:209` |
| `errors.not_found` | 内容不存在或无权访问 | This content does not exist or you don't have access. | `utils.js:208` |
| `errors.passcode_required` | 该活动需要口令，请先解锁 | This event requires a passcode. Please unlock it first. | `utils.js:193` |
| `errors.rate_limited` | 尝试过于频繁，请稍后再试 | Too many attempts. Please wait and try again. | `utils.js:196` |
| `errors.request_failed` | 请求失败，请重试 | Request failed. Please try again. | `utils.js:211` |
| `errors.session_busy` | 上传正在完成处理，请稍候重试 | This upload is finishing in another request. Please retry shortly. | `utils.js:203` |
| `errors.session_closed` | 上传会话已过期，请重新上传 | The upload session expired. Please upload again. | `utils.js:200` |
| `errors.storage_unavailable` | 服务器存储暂时不可用，请稍后重试 | Server storage is temporarily unavailable. Please try again. | `utils.js:205` |
| `errors.too_many_uploads` | 未完成的上传过多，请稍后再试 | Too many unfinished uploads. Please try again later. | `utils.js:202` |
| `errors.unsupported_type` | 不支持的文件类型（仅支持 JPG / PNG / HEIC / MP4 / MOV） | Unsupported file type (JPG, PNG, HEIC, MP4 or MOV only). | `utils.js:198` |
| `errors.uploads_closed` | 上传已截止 | Uploads are closed. | `utils.js:194` |
| `failure.image_decode_failed` | 图片解码失败 | Image decode failed | `utils.js:72` |
| `failure.image_processing_failed` | 图片处理失败 | Image processing failed | `utils.js:73` |
| `failure.storage_unavailable` | 存储暂时不可用 | Storage temporarily unavailable | `utils.js:77` |
| `failure.unknown` | 处理失败 | Processing failed | `utils.js:78` |
| `failure.validation_failed` | 文件校验未通过 | File validation failed | `utils.js:76` |
| `failure.video_poster_failed` | 视频封面生成失败 | Video poster generation failed | `utils.js:75` |
| `failure.video_transcode_failed` | 视频转码失败 | Video transcoding failed | `utils.js:74` |
| `share.lan` | 局域网 | LAN | `utils.js:165` |
| `share.public` | 公网 | Public | `utils.js:169` |
