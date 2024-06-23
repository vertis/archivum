pub mod download;
pub mod download_starred;
pub mod download_repo;
pub mod upload;
pub mod mirror;
pub mod mirror_starred;

pub use download::execute as download;
pub use download_starred::execute as download_starred;
pub use download_repo::execute as download_repo;
pub use upload::execute as upload;
pub use mirror::execute as mirror;
