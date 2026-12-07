# Quản lý nội dung và lịch đăng Facebook và TikTok

**Trạng thái:** Chủ dự án đã duyệt thiết kế · 07/12/2026

Đọc tài liệu này trước khi lập kế hoạch triển khai hoặc thay đổi nghiệp vụ. Chủ dự án đã chọn làm công cụ nội bộ trước, sau đó mở SaaS. FastAPI là backend, React thuần là frontend và PostgreSQL là cơ sở dữ liệu triển khai. Mốc hiện tại là M0, tập trung API kết nối Facebook Pages và TikTok cùng luồng kiểm tra quyền đọc.

## Bài toán và kết quả cần đạt

Đội content cần một nơi để kết nối các tài khoản do mình quản lý, biến brief thành nội dung phù hợp từng kênh, duyệt bài, lên lịch và biết kết quả sau khi gửi. Facebook và TikTok có màn hình kết nối và thao tác riêng. Cả hai dùng chung editor, phê duyệt, lịch và lịch sử.

Ví dụ, từ một brief ra mắt sản phẩm, agent tạo bản Facebook gồm nội dung và link, cùng bản TikTok gồm hook, kịch bản, shot list và caption. Editor tinh chỉnh từng bản và tải video lên. Admin duyệt rồi hẹn giờ riêng cho từng tài khoản. Nếu bài Facebook đã đăng và TikTok đang chờ thao tác, hai ô trên lịch hiển thị đúng hai trạng thái đó.

| Hướng đã cân nhắc | Quyết định thiết kế |
| --- | --- |
| Hai dashboard độc lập | Dễ thử API riêng. Đội phải quản lý bản nháp và lịch ở hai nơi. |
| Lõi quản lý bài chung, module theo nền tảng | Hướng đề xuất để duyệt. Dùng chung nghiệp vụ biên tập và tách logic API, quyền và định dạng theo kênh. |
| SaaS đầy đủ từ đầu | Đưa onboarding khách hàng, xét duyệt API công khai và vận hành nhiều workspace vào giai đoạn mở SaaS. |

## Phạm vi MVP

- **Workspace theo lời mời.** Một workspace nội bộ có thể kết nối nhiều Facebook Page và nhiều tài khoản TikTok. Mọi dữ liệu và quyền được ràng buộc với workspace từ đầu.
- **Tài khoản.** Admin kết nối, chọn tài sản được phép, xem quyền, đồng bộ bài gần đây, kết nối lại và ngắt kết nối. Những công cụ chỉ có trong dashboard gốc được mở bằng liên kết đến nền tảng.
- **Nội dung.** Editor nhập brief, yêu cầu agent tạo bản nháp, viết tay hoặc sửa bản nháp, đính kèm video và gửi duyệt. Facebook bắt đầu với bài chữ hoặc link. TikTok bắt đầu với video do đội cung cấp và caption hoặc kịch bản do agent hỗ trợ.
- **Lịch và lịch sử.** Lên lịch, đổi giờ, hủy trước khi bắt đầu xử lý và đăng ngay từ bản đã duyệt. Lịch và lịch sử được lọc theo ngày, kênh, tài khoản và trạng thái. Bài đã đồng bộ từ nền tảng hiển thị theo nguồn gốc, bên cạnh bài do hệ thống quản lý.
- **Giai đoạn sau.** Mở onboarding cho khách hàng, mở thêm định dạng và quyền API theo nhu cầu. Quảng cáo, inbox, quản lý bình luận, dashboard phân tích và dựng video bằng AI nằm sau MVP.

### Vai trò đề xuất

| Vai trò | Quyền trong MVP |
| --- | --- |
| `Editor` | Xem các tài khoản và lịch trong workspace, tạo nội dung, chạy agent, sửa bản nháp và gửi duyệt. |
| `Admin` | Có quyền của Editor, quản lý thành viên và kết nối, duyệt hoặc trả bài kèm lý do, lên lịch, đổi giờ, hủy, đăng ngay, đối soát và xác nhận đăng thủ công. Admin có thể duyệt bản của mình trong workspace nội bộ. |

Quyền của workspace và quyền của nền tảng được kiểm tra riêng. Tác vụ đăng cần cả quyền nội bộ lẫn quyền API trên đúng tài khoản đích. Với luồng thủ công, người thực hiện sử dụng quyền của mình trên dashboard gốc.

## Kết nối tài khoản và quyền API

Workspace dùng tài khoản theo lời mời. Trong M0, tài khoản nội bộ dùng email và mật khẩu để vào lần đầu và chọn **Liên kết đăng nhập Facebook** hoặc **Liên kết đăng nhập TikTok**. Các lần sau có thể đăng nhập trực tiếp qua tài khoản nền tảng đã liên kết. Backend dùng định danh đã xác thực từ API và membership hiện hành để mở phiên. Đăng nhập nền tảng không tự tạo thành viên mới. Cookie ứng dụng giữ phiên workspace.

Nút **Kết nối Facebook** hoặc **Kết nối TikTok** bắt đầu luồng OAuth từ workspace đang đăng nhập để cấp quyền dữ liệu riêng với đăng nhập. Backend kiểm tra `state` dùng một lần, mục đích và nền tảng, rồi đối chiếu phiên hoặc trình duyệt bắt đầu luồng. Cookie phiên Facebook và TikTok thuộc trình duyệt trên domain của nền tảng. Connector dùng access token do nền tảng cấp để gọi API chính thức. [Facebook Login và Graph API](https://developers.facebook.com/docs/graph-api/get-started) · [TikTok Login Kit](https://developers.tiktok.com/docs/en/login-kit-overview)

- Lưu token mã hóa phía server và giữ khóa mã hóa ngoài cơ sở dữ liệu. Frontend, agent và log nhận metadata cần thiết đã bỏ thông tin xác thực. Dùng thời hạn nền tảng trả về và lưu refresh token mới khi TikTok xoay vòng. [Vòng đời token TikTok](https://developers.tiktok.com/docs/en/oauth-user-access-token-management/)
- Hiển thị năng lực theo tài khoản, gồm đọc bài, đăng qua API hoặc mở luồng thủ công. Năng lực dựa vào scope đã cấp, quyền trên tài sản và trạng thái xét duyệt đã xác minh. Khi thiếu quyền hoặc token hết hiệu lực, UI hiển thị lý do và đường kết nối lại.
- Ngắt kết nối dừng các lịch API chưa bắt đầu cho tài khoản liên quan, thu hồi quyền khi nền tảng hỗ trợ và xóa credential đã lưu. Với yêu cầu đang gửi, lưu kết quả nếu nhận được hoặc chuyển sang đối soát. Lịch đã dừng cần Admin kiểm tra và lên lịch lại sau khi kết nối thành công.

| Tích hợp | Thao tác và điều kiện |
| --- | --- |
| **Facebook Pages** | Facebook Login cấp quyền cho người quản lý Page. Dùng `GET /me/accounts` để chọn Page, `GET /{page-id}/published_posts` để đọc bài đã đăng và `POST /{page-id}/feed` để đăng bài chữ hoặc link. Kiểm chứng `pages_show_list`, `pages_read_engagement`, `pages_manage_posts` và quyền `CREATE_CONTENT` cho luồng đăng, cùng quyền riêng của endpoint đọc. Xác minh App Review trước khi mở các quyền cần Advanced Access cho khách hàng. [User Accounts](https://developers.facebook.com/docs/graph-api/reference/user/accounts/) · [Page Published Posts](https://developers.facebook.com/docs/graph-api/reference/page/published_posts/) · [Page Feed](https://developers.facebook.com/docs/graph-api/reference/page/feed/) · [Meta App Review](https://developers.facebook.com/docs/insights/overview) |
| **TikTok Login Kit và Display API** | Dùng `GET /v2/user/info/` với `user.info.basic` và `POST /v2/video/list/` với `video.list`. Kết quả gồm hồ sơ cơ bản, như ID, tên hiển thị và avatar, cùng metadata video công khai của tài khoản đã cấp quyền. Quyền đọc được kiểm chứng riêng với quyền đăng. [Get User Info](https://developers.tiktok.com/docs/en/tiktok-api-v2-get-user-info) · [List Videos](https://developers.tiktok.com/docs/en/tiktok-api-v2-video-list/) |
| **TikTok nội bộ** | Mặc định có luồng thủ công. Khi chưa kết nối được Display API, Admin có thể nhập đích với handle và URL hồ sơ do đội quản lý. Nếu đủ điều kiện TikTok for Business Accounts API, kiểm chứng quyền OAuth riêng, endpoint `/v1.3/business/video/publish/` và `/v1.3/business/publish/status/`, cùng yêu cầu xác minh miền media trước khi bật đăng qua API. [Accounts API](https://business-api.tiktok.com/portal/docs/accounts-api-overview/v1.3) · [Endpoint Business API](https://business-api.tiktok.com/portal/docs/available-tools-in-tiktok-social-mcp-server/v1.3) · [Xác minh miền media](https://ads.tiktok.com/gateway/docs/index?doc_id=1769324038780930&identify_key=c0138ffadd90a955c1f0670a56fe348d1d40680b3c89461e09f78ed26785164b&language=ENGLISH) |
| **TikTok khi mở SaaS** | Sau khi được cấp `video.upload`, có thể gửi bản nháp video bằng `POST /v2/post/publish/inbox/video/init/` để creator hoàn tất trong TikTok. Direct Post cần `video.publish`, UX đúng hướng dẫn và audit để đăng công khai. Luồng Direct Post lấy thông tin creator mới nhất, cho creator chọn quyền riêng tư, xác nhận nội dung và consent trước khi gửi. Hướng dẫn Direct Post loại trừ công cụ chỉ phục vụ tài khoản một đội quản lý. Tính năng đăng hẹn giờ qua luồng này cần được xác minh riêng khi xét duyệt. [Upload](https://developers.tiktok.com/docs/en/content-posting-api-reference-upload-video) · [Direct Post](https://developers.tiktok.com/docs/en/content-posting-api-reference-direct-post) · [Content Sharing Guidelines](https://developers.tiktok.com/docs/en/content-sharing-guidelines) |

Danh tính do provider trả về là căn cứ liên kết tài khoản đã xác thực. Handle phục vụ hiển thị. Khi chuyển đích TikTok thủ công sang đích đã kết nối hoặc chuyển giữa hai sản phẩm TikTok, Admin xác nhận rõ tài khoản đích trước khi dùng cho một lượt đăng mới.

## Luồng soạn bài và đăng bài

```mermaid
flowchart LR
    A[Nhập brief] --> B[Tạo bản nháp theo kênh]
    B --> C[Editor kiểm tra và gửi duyệt]
    C --> D[Admin duyệt phiên bản cho từng tài khoản]
    D --> E[Đăng ngay hoặc lên lịch]
    E --> F[Worker gọi API khi đủ quyền]
    E --> G[Nhắc người phụ trách nếu đăng thủ công]
    F --> H[Lịch sử và kết quả từng tài khoản]
    G --> H
```

1. **Soạn và duyệt.** Một bài có thể có nhiều đích đăng. Duyệt theo từng tài khoản và phiên bản. Phiên bản đã duyệt giữ nội dung, tài sản media và tuỳ chọn đăng của đúng đích. Editor có thể soạn phiên bản thay thế trong khi lịch cũ vẫn trỏ tới bản đã duyệt. Khi Admin chấp nhận phiên bản thay thế, hệ thống hủy lịch cũ còn chờ trong cùng giao dịch và yêu cầu chọn lịch mới. Nếu lượt gửi cũ đã bắt đầu, hiển thị trạng thái để Admin kiểm tra kết quả trước khi thay lịch. Đổi tài khoản đích cho một lịch cần Admin hủy lịch cũ và duyệt phiên bản ở tài khoản mới.
2. **Lên lịch.** Admin chọn giờ theo múi giờ của workspace, mặc định `Asia/Ho_Chi_Minh`. Backend lưu thời điểm theo UTC. Mỗi đích có một lịch đang hoạt động cho phiên bản hiện hành. Admin có thể đổi giờ hoặc hủy lịch còn chờ. Đổi giờ giữ nguyên phê duyệt nếu đích và nội dung giữ nguyên. Đăng ngay dùng cùng luồng đặt job với thời điểm đến hạn là hiện tại.
3. **Gửi qua API.** Worker nhận job từ PostgreSQL, kiểm tra lại phiên bản, kết nối và năng lực đăng trước khi gửi. Facebook MVP gọi publish tại giờ đã đặt trong hệ thống. Khi provider xử lý bất đồng bộ, lưu mã theo dõi và lấy trạng thái qua API. Lưu mã bài từ provider khi có.
4. **Đăng TikTok thủ công.** Đến giờ, lịch chuyển sang **Chờ đăng thủ công** và nhắc ngay trong ứng dụng. Màn hình hiển thị tài khoản đích, video, caption đã duyệt và nút mở TikTok Studio. Admin hoàn tất trên TikTok, sau đó lưu URL bài để xác nhận trong hệ thống. Lịch sử ghi nguồn xác nhận là người dùng. [TikTok Studio](https://newsroom.tiktok.com/helping-creators-bring-creativity-to-life-with-tiktok-studio?lang=en)
5. **Kết quả theo từng đích.** Khi một đích lỗi, những đích còn đủ điều kiện tiếp tục chạy độc lập. Chỉ đánh dấu **Đã đăng** khi provider xác nhận hoàn tất hoặc Admin gửi URL cho luồng thủ công. Bản nháp gửi qua TikTok Upload hiển thị **Chờ người dùng hoàn tất trên TikTok** cho tới khi có kết quả. [TikTok Post Status](https://developers.tiktok.com/docs/en/content-posting-api-reference-get-video-status)

| Nhóm | Trạng thái và ý nghĩa |
| --- | --- |
| Phiên bản nội dung | **Bản nháp**, **Chờ duyệt**, **Cần chỉnh sửa**, **Đã duyệt**. Lịch chỉ trỏ tới phiên bản đã duyệt. |
| Lượt đăng đang mở | **Đã lên lịch**, **Đang gửi**, **Đang xử lý ở nền tảng**, **Chờ đăng thủ công**. |
| Lượt đăng cần can thiệp | **Cần kết nối lại** khi mất quyền hoặc token. **Cần đối soát** khi chưa rõ provider đã nhận bài hay chưa. |
| Lượt đăng đã kết thúc | **Đã đăng**, **Thất bại** với lý do rõ, hoặc **Đã hủy** khi hủy trước lúc gửi. |

### Gửi trùng và mất kết nối

- Ghi lịch và job trong một giao dịch. Worker giữ quyền xử lý riêng từng job bằng cơ chế claim nguyên tử trên DB. Đổi giờ, hủy hoặc nhận job cùng lúc dùng cùng điều kiện trạng thái để xác định thao tác nào đến trước.
- Retry có giới hạn cho lỗi mà provider xác nhận chưa chấp nhận yêu cầu, với backoff và tôn trọng `Retry-After` nếu có. Nếu gửi xong mà mất phản hồi hoặc worker chết giữa chừng, đối soát qua mã thao tác nếu có. Khi kết quả vẫn chưa rõ, dừng tại **Cần đối soát** để Admin kiểm tra trước khi quyết định gửi lại.
- Khi khả năng đăng API biến mất, giữ nguyên lý do và để Admin chọn lại cách thực hiện. Kết quả phải phân biệt thao tác đang xử lý, bản nháp đã gửi tới TikTok và bài thực sự đã xuất bản.

## Kiến trúc và dữ liệu

**Frontend** nằm trong `frontend/` và dùng React + Vite, JavaScript, CSS và `fetch`. M0 có giao diện đăng nhập và kết nối tài khoản. Các mốc sau thêm **Soạn và duyệt bài**, **Lịch** và **Lịch sử đăng** trong cùng frontend. UI chỉ gọi HTTP API qua các đường dẫn tương đối để phiên đăng nhập và callback OAuth dùng cùng origin trình duyệt.

**Backend** FastAPI nằm trong `app/` cùng bộ kiểm thử Python. Connector Meta và TikTok xử lý API riêng. Các mốc sau thêm `posts`, `publishing`, `agents` và chạy worker Python riêng với API. PostgreSQL lưu trạng thái và đóng vai trò hàng đợi. Lưu video trong kho file riêng tư và lưu metadata trong DB. M0 xác định môi trường lưu trữ dùng được với luồng TikTok đã chọn.

| Thực thể | Trách nhiệm |
| --- | --- |
| `Workspace`, `Membership` | Thành viên, vai trò và múi giờ của workspace. |
| `Connection`, `SocialAccount` | Grant OAuth và token được bảo vệ nằm ở kết nối. Tài khoản đích có định danh provider, trạng thái và quyền. Một grant Meta có thể cho phép chọn nhiều Page. Đích TikTok thủ công có thể tồn tại trước kết nối. |
| `Post`, `PostTarget`, `PostRevision`, `MediaAsset` | Brief chung, từng đích đăng, lịch sử phiên bản theo đích và metadata file. Phiên bản đã duyệt trỏ tới nội dung media cố định. |
| `Publication`, `PublicationAttempt` | Thời gian, cách đăng, phiên bản đã duyệt, trạng thái, mã bài hoặc mã theo dõi và lịch sử lần gửi. |
| `ImportedPost`, `AgentRun`, `AuditEvent` | Bài đọc từ provider, đầu ra có cấu trúc của agent và lịch sử hành động. Dùng ID do provider trả về để tránh nhân đôi một bài khi đồng bộ lại. |

API của ứng dụng phục vụ sáu nhóm thao tác gồm phiên và thành viên, kết nối và đồng bộ, nháp và phiên bản, duyệt bài, lịch và kết quả đăng, chạy agent. FastAPI là nơi kiểm tra quyền và điều kiện chuyển trạng thái. Worker nhận ID job và tra dữ liệu trong workspace gắn với job. Log sự kiện lưu actor, tài khoản đích, phiên bản và kết quả đã loại thông tin bí mật.

## Bộ skill cho agent và connector

MVP dùng pipeline có thứ tự **lập ý tưởng → viết theo kênh → rà soát**. Mỗi skill có mã định danh, schema đầu vào và đầu ra, điều kiện sử dụng, lỗi có thể gặp và ví dụ. Giữ prompt cùng phiên bản của skill. Rà soát của agent trả về nhận xét để người duyệt quyết định.

| Skill | Đầu vào và đầu ra |
| --- | --- |
| `content.plan` | Brief và hướng dẫn thương hiệu → hướng tiếp cận, thông điệp và đề xuất theo kênh. |
| `content.write_facebook` | Hướng tiếp cận, dữ liệu sản phẩm và CTA → bản nháp Facebook có chữ hoặc link. |
| `content.write_tiktok` | Hướng tiếp cận và dữ liệu sản phẩm → hook, kịch bản, shot list, caption. |
| `content.review` | Nháp và quy tắc thương hiệu → lỗi về định dạng, nhận xét biên tập, thông tin cần xác minh. |
| `facebook.list_pages`, `facebook.read_posts`, `facebook.publish_post` | Mỗi chức năng ánh xạ tới một thao tác Pages API ở bảng kết nối. Admin hoặc backend điều phối đọc. Worker gửi bản được duyệt và trả ID hoặc lỗi đã chuẩn hóa. |
| `tiktok.read_profile`, `tiktok.list_videos` | Connector gọi Display API theo scope. Trả metadata để hiển thị hoặc dữ liệu đã lọc cần cho biên tập. |
| `tiktok.publish_business`, `tiktok.get_business_publish_status` | Gửi video và tra trạng thái bằng mã thao tác qua Accounts API khi quyền Business đã được xác minh. |
| `tiktok.upload_draft`, `tiktok.get_content_post_status` | Khi mở SaaS và được cấp quyền, gửi bản nháp bằng Upload API và tra `publish_id` qua `POST /v2/post/publish/status/fetch/`. [TikTok Post Status](https://developers.tiktok.com/docs/en/content-posting-api-reference-get-video-status) |

Agent nội dung chỉ nhận brief, tài liệu thương hiệu và dữ liệu đã lọc trong workspace. Backend kiểm tra schema và lưu kết quả hợp lệ thành đề xuất để Editor áp dụng. Bản nháp đang sửa giữ nguyên nếu agent trả kết quả muộn hoặc lỗi. Chỉ Admin thực hiện phê duyệt và đặt lịch. Connector giữ credentials, còn worker thực hiện tác vụ đăng từ lịch đã được xác thực.

## Lộ trình và tiêu chí nghiệm thu

| Mốc | Kết quả cần chứng minh |
| --- | --- |
| **M0. Xác minh quyền API** | Dùng tài sản kiểm thử do đội quản lý để xác minh Facebook Login, quyền Page, đọc bài và đăng bài chữ hoặc link. Kiểm tra Login Kit, Display API và hồ sơ xin Accounts API cho TikTok. Ghi rõ ma trận capability theo tài sản. Chọn luồng TikTok thủ công khi chưa xác minh được quyền ghi. |
| **M1. Luồng Facebook từ đầu đến cuối** | Admin kết nối Page, Editor gửi bài, Admin duyệt, đặt lịch và nhìn thấy mã bài trên lịch sử sau khi worker gửi. Kiểm thử thiếu quyền, hủy hoặc đổi giờ, lỗi giữa chừng, hết hạn kết nối và hai worker nhận cùng job. |
| **M2. TikTok và pipeline agent** | Một brief sinh hai bản nháp sửa được. TikTok thủ công đi từ lịch đến bộ nội dung đã duyệt và xác nhận bằng URL. Chỉ bật Business publish nếu M0 xác minh được ghi và theo dõi trạng thái. Kiểm thử thay đổi bản đã duyệt và một đích lỗi trong bài có nhiều đích. |
| **M3. SaaS** | Kiểm thử hai workspace để chứng minh không đọc, sửa hoặc đăng sang workspace khác. Thêm onboarding khách hàng. Mở quyền công khai theo App Review hoặc audit và kiểm chứng luồng ngắt kết nối, xóa dữ liệu cùng giới hạn theo workspace. |

Các kiểm thử dùng fixture hoặc mock phải phân biệt với kiểm thử bằng tài sản thật. Chỉ xác nhận một quyền API hoạt động khi gọi thành công trên tài sản kiểm thử với grant tương ứng. Điều kiện API chưa có sẽ được xử lý trong M0 cùng phương án thủ công đã định nghĩa.

### Chạy backend và frontend trong M0

1. Từ gốc repo, tạo virtual environment và cài backend với `python -m pip install -e "./app[test]"`. Sao chép `.env.example` thành `.env` nếu thiếu file và tạo khóa cho `MANAGER_TOKEN_ENCRYPTION_KEY` bằng `python -m manager_account generate-key` khi thiết lập mới.
2. Dùng `python -m manager_account init-admin --email <email>` để tạo Admin đầu tiên cho workspace `internal`. CLI nhận mật khẩu trực tiếp ở terminal. SQLite phục vụ chạy nhanh trên máy phát triển. Môi trường dùng PostgreSQL đặt `MANAGER_DATABASE_URL` theo dạng `postgresql+psycopg://...` trước khi khởi tạo Admin.
3. Chạy `python -m manager_account serve` từ gốc repo. FastAPI nghe ở `127.0.0.1:8001`. Trong terminal khác, chạy `npm --prefix frontend ci` và `npm --prefix frontend run dev`. Mở `http://localhost:8000` để vào frontend. Vite chuyển `/api`, `/docs`, `/redoc`, `/openapi.json` và `/health` tới FastAPI với nguyên `Host` và `Origin`. Nếu đổi port FastAPI, đặt `MANAGER_API_TARGET` cho tiến trình Vite.
4. Trong dashboard Meta, khai báo đúng URL callback `/api/oauth/facebook/callback` trên origin của app. Cấu hình App ID và App Secret vào `.env`. Nếu app dùng cấu hình Facebook Login for Business cấp **user access token**, đặt `MANAGER_META_LOGIN_CONFIG_ID` cho kết nối Page và dùng `MANAGER_META_SSO_CONFIG_ID` riêng, chỉ cấp quyền nhận diện, cho đăng nhập workspace.
5. Với TikTok Web, đặt `MANAGER_BASE_URL` thành origin HTTPS phục vụ ứng dụng, đăng ký URL callback `/api/oauth/tiktok/callback` tại Login Kit, rồi cấu hình Client Key và Client Secret trong `.env`. Người dùng thử nghiệm cần được thêm vào sandbox hoặc có quyền dùng app đã được xét duyệt. Đăng nhập workspace trên cùng origin trước khi bấm kết nối. [Login Kit Web](https://developers.tiktok.com/docs/en/login-kit-web) · [TikTok Sandbox](https://developers.tiktok.com/docs/en/add-a-sandbox)
6. Khởi động lại backend sau khi đổi `.env`. Đăng nhập nội bộ và liên kết phương thức đăng nhập một lần. Sau đó có thể đăng xuất và kiểm tra nút đăng nhập qua Facebook hoặc TikTok. Kiểm tra quyền dữ liệu bằng luồng **Kết nối** riêng. Với Facebook, chọn Page để thêm vào workspace rồi đọc bài gần đây. Reverse proxy cần bỏ query string của callback OAuth khỏi access log.

Chạy `python -m pytest -q app` để kiểm tra luồng với provider mô phỏng và DB thật. Đặt `TEST_DATABASE_URL` trỏ tới cơ sở dữ liệu PostgreSQL kiểm thử riêng để chạy cùng bộ ca trên PostgreSQL. `npm --prefix frontend run build` sinh static assets trong `frontend/dist`. Để thử bản build, dừng Vite dev và chạy `npm --prefix frontend run preview` cùng FastAPI. Khi triển khai, web server phục vụ static assets và chuyển các đường dẫn API tương ứng tới backend trên cùng origin đã đặt trong `MANAGER_BASE_URL`.

## Steering cho mọi agent

1. Đọc trạng thái tài liệu và mốc hiện hành. Khi chủ dự án duyệt, cập nhật quyết định vào tài liệu này để agent tiếp theo có cùng bối cảnh.
2. Bám theo luồng người dùng và chỉ đổi phần liên quan. Ưu tiên một API, một worker, PostgreSQL và các module hiện có. Xác định tiêu chí kiểm chứng trước khi sửa mã. [Karpathy Guidelines](https://github.com/multica-ai/andrej-karpathy-skills/blob/main/skills/karpathy-guidelines/SKILL.md)
3. Khi thêm một tính năng platform, kiểm tra tài liệu chính thức và ghi lại endpoint, quyền, loại tài sản, dữ liệu trả về và hành vi khi quyền bị thu hồi. Backend thực thi cùng ranh giới quyền mà UI hiển thị.
4. Khi sửa luồng đăng, bảo toàn workspace, tài khoản đích, phiên bản đã duyệt, mã provider và khả năng đối soát. Kiểm thử trạng thái bình thường lẫn thao tác lặp hoặc đến đồng thời.
5. Khi có điểm chưa rõ, đọc yêu cầu người dùng, tài liệu này và bằng chứng sẵn có trước. Tự chọn giá trị mặc định có thể đảo ngược cho chi tiết triển khai. Chỉ hỏi khi câu trả lời thay đổi nghiệp vụ, quyền hoặc phạm vi. Nếu phải hỏi, gộp các điểm phụ thuộc và nêu lựa chọn ngắn gọn.
