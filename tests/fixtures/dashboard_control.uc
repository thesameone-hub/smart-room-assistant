import { parse_settings } from './control.uc';

const accepts = [
    '{"op":"display","on":true}',
    '{"op":"brightness","value":6}',
    '{"op":"pages","order":"9012345678","visible":769,"rotate":512,"home":9,"return_minutes":0}',
    '{"op":"read_pages"}',
    '{"op":"read_lighting"}',
    '{"op":"rotation","on":true,"seconds":60,"smart":true}',
    '{"op":"lighting","mode":1,"scale":3,"brightness":85,"manual_brightness":55,"color":"205080"}',
    '{"op":"smart_pages","order":"9012345678","visible":769,"rotate":512,"home":9,"return_minutes":0,"sensors":"00000000000000000000000000000000000000000000000000000000000000000000000000000000"}',
    '{"op":"clock","style":3,"fields":31,"row":2,"battery":1,"format24":true}',
    '{"op":"notify","title":"Fixture","body":"Check the room, please","duration":5,"wake":true,"urgent":false}'
];
const rejects = [
    '{"op":"ota"}',
    '{"op":"reset_pages"}',
    '{"op":"pages","order":"9012345678","visible":513,"rotate":0,"home":9,"return_minutes":0}',
    '{"op":"read_pages","sensors":"0"}',
    '{"op":"lighting","mode":1,"scale":4,"brightness":85,"manual_brightness":55,"color":"205080"}',
    '{"op":"lighting","mode":1,"scale":3,"brightness":86,"manual_brightness":55,"color":"205080"}',
    '{"op":"smart_pages","order":"9012345678","visible":769,"rotate":512,"home":9,"return_minutes":0,"sensors":"0"}',
    '{"op":"pages","order":"0123456789","visible":1023,"rotate":0,"home":9,"return_minutes":0}',
    '{"op":"brightness","value":6,"value":5}',
    '{"op":"display","on":1}',
    '{"op":"brightness","value":7}',
    '{"op":"snooze","topic":"#"}',
    '{"op":"pages","order":"9876543210","visible":1,"rotate":0,"home":9,"return_minutes":0}',
    '{"op":"pages","order":"9876543211","visible":1,"rotate":0,"home":0,"return_minutes":0}',
    '{"op":"notify","title":"Fixture","body":"\\u000a","duration":5,"wake":true,"urgent":false}',
    '{"op":"brightness","value":[6]}'
];
for (let message in accepts) if (!parse_settings(message)) exit(1);
for (let message in rejects) if (parse_settings(message)) exit(2);
print('Router control validation fixture passed.\n');
