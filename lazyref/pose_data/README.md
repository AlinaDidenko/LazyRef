# Offline pose comparison

The search worker reads local previews and the chosen guide. It compares visible
joints, body angles, bends and reach. It saves aggregate comparisons, without
raw landmarks. The separate knee check is retained for existing leg-crossing
requests. The CPU worker never downloads models. If a file is missing, damaged
or still processing, the regular assessment determines the selection.

The NanoDet and MediaPipe models are unchanged from OpenCV Zoo. See the [Apache 2.0 license](LICENSE).

- [NanoDet-Plus](https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_nanodet)
- [Person detector](https://github.com/opencv/opencv_zoo/tree/main/models/person_detection_mediapipe)
- [Pose estimation](https://github.com/opencv/opencv_zoo/tree/main/models/pose_estimation_mediapipe)

The [RTMPose-s body7](https://github.com/open-mmlab/mmpose/tree/main/projects/rtmpose)
ONNX model comes from the [OpenMMLab 420e 256 × 192 release](https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/rtmpose-s_simcc-body7_pt-body7_420e-256x192-acd4a1ef_20230504.zip).
Only the filename changed. See the [MMPose project license](LICENSE-MMPose).

## SHA-256

- `person_detection_mediapipe_2023mar.onnx`  
  `47fd5599d6fa17608f03e0eb0ae230baa6e597d7e8a2c8199fe00abea55a701f`
- `pose_estimation_mediapipe_2023mar.onnx`  
  `9d89c599319a18fb7d2e28451a883476164543182bafca5f09eb2cf767ed2f3f`
- `rtmpose-s_body7_256x192.onnx`  
  `9aeb635b83f86aea45cf45d85798f7eba1a162de8e0d721c44e54fe5eebaf47d`
- `object_detection_nanodet_2022nov.onnx`  
  `4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186`
